"""The multi-output emulator: its predictions and their variances, conditioning, the latent
covariance, save/load and its refusals, and the ``emulate`` command.

Known-good control: two smooth analytic outputs of three unit-cube inputs,

    f1(x) = sin(2 pi x0) + x1^2        (range 2.997 over the cube, measured on 4096 Sobol points)
    f2(x) = exp(-x2) + x0 x1           (range 1.518)

plus Gaussian noise of standard deviation :data:`NOISE_SD` = 0.05 with V = 0.05^2 declared, fitted
on 64 scrambled Sobol points (seed 2) and judged on 128 others (seed 102) with their own noise:
|z| < 2 for at least 90% of the 256 (output, point) pairs, z = (y - mu) / sqrt(var_emu + nugget +
V), and per output an RMSE below sqrt(0.05^2 + (0.03 x range)^2) (no prediction of a noisy value
beats its noise; the emulator's own error must stay below 3% of the function's range): 0.1029 for
f1 (0.10288) and 0.0676 for f2.

Known-bad control: the same data fitted with the noise ignored (``alpha`` 1e-10 and no white-noise
term) interpolates the noise and is overconfident: with its own predictive variance and V omitted,
its |z| < 2 fraction over the same 256 pairs is below 0.8 (measured 0.6016 at noise 0.05, which
holds the 0.05 margin, so the noise was not raised).

The variance calibration (a scale on each column's latent and nugget variances fitted on one
training set's leave-one-run-out residuals) has controls of its own, each known-good answer worked
independently of the code under test: the closed-form residuals and variances against direct refits
that leave each run out (and, known-bad, against row-wise leave-one-out on a duplicated run); the
scale on data drawn from the GP's own prior (near 1, and near 4 with the draw doubled); the
bracket rule and the dropping of rows without a usable variance on arrays; a sub-box wave that a
box-wide variance overstates; the record's fields, the format version and ``--calibrate-set``.
"""

import contextlib
import dataclasses
import io
import json
import math
import os
import re
import signal
import sys
import threading
import unittest
import warnings
from unittest import mock

import numpy as np
from scipy.stats import qmc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.multi_emulator as multi_emulator  # noqa: E402
from common import assert_approx, tmp_path  # noqa: E402
from fixtures import COLUMNS_FILE, HandStoreCase, analytic_spec_raw, stored_k0  # noqa: E402
from mimic_bench.component_contracts import TargetColumn  # noqa: E402
from mimic_bench.environment import _reset_cache, environment  # noqa: E402
from mimic_bench.multi_emulator import (  # noqa: E402
    CALIBRATION_MIN_ROWS,
    EMULATOR_JSON,
    EMULATORS,
    ENVIRONMENT_JSON,
    LAMBDA_MAX,
    SOLVED,
    TOO_FEW_ROWS,
    UNDETERMINED,
    UPPER,
    EmulatorError,
    FitSettings,
    calibrate_column,
    fit_emulator,
    fit_variance_scale,
    leave_one_run_out,
    load_emulator,
    save_emulator,
)
from mimic_bench.statistic_columns import LOG10E  # noqa: E402
from mimic_bench.store_files import LOCK_NAME  # noqa: E402
from mimic_bench.training import VARIANCE_FLOOR, TrainingData, TrainingRun  # noqa: E402
from mimic_bench.validation import compute_measures  # noqa: E402
from sklearn.exceptions import ConvergenceWarning  # noqa: E402
from sklearn.gaussian_process import GaussianProcessRegressor  # noqa: E402
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel  # noqa: E402

NOISE_SD = 0.05
"""The known-good control's noise standard deviation (and the known-bad's: not raised)."""

RANGES = (2.997, 1.518)
"""The outputs' ranges over the unit cube (max - min on 4096 unscrambled Sobol points:
2.99740687 and 1.51841393)."""

INPUTS = ("x0", "x1", "x2")
COLUMNS = (
    TargetColumn("f1", "analytic", "analytic", None, None),
    TargetColumn("f2", "analytic", "analytic", None, None),
)


def analytic(X: np.ndarray) -> np.ndarray:
    """f1 and f2 of the module docstring, one column each."""
    return np.column_stack(
        [np.sin(2 * np.pi * X[:, 0]) + X[:, 1] ** 2, np.exp(-X[:, 2]) + X[:, 0] * X[:, 1]]
    )


def synthetic_data(X: np.ndarray, Y: np.ndarray, V: np.ndarray) -> TrainingData:
    """Training data of the analytic control (no store: identities are placeholders)."""
    return TrainingData(
        sets=("synthetic",),
        inputs=INPUTS,
        X=X,
        Y=Y,
        V=V,
        columns=COLUMNS,
        runs=(),
        excluded=(),
        supported=(True, True),
        unsupported=(),
        floored=(0, 0),
        reducer_set_identity="0" * 64,
        code={},
        identity="1" * 64,
    )


def control(noise_sd: float = NOISE_SD):
    """The control's 64 training and 128 held-out points, noisy outputs and declared V."""
    rng = np.random.default_rng(2)
    X = qmc.Sobol(3, scramble=True, rng=2).random(64)
    held = qmc.Sobol(3, scramble=True, rng=102).random(128)
    Y = analytic(X) + rng.normal(0.0, noise_sd, (64, 2))
    held_y = analytic(held) + rng.normal(0.0, noise_sd, (128, 2))
    return X, Y, np.full((64, 2), noise_sd**2), held, held_y


def noise_ignored_fraction(noise_sd: float = NOISE_SD) -> float:
    """The known-bad control's |z| < 2 fraction: each output fitted with alpha 1e-10 and no
    white-noise term (standardised y, the same kernel otherwise), z with its own predictive
    variance and V omitted."""
    X, Y, _, held, held_y = control(noise_sd)
    inside = []
    for k in range(2):
        mean, sd = Y[:, k].mean(), Y[:, k].std()
        kernel = ConstantKernel(1.0, (1e-2, 1e3)) * Matern(np.full(3, 0.3), (1e-2, 1e2), nu=2.5)
        model = GaussianProcessRegressor(
            kernel, alpha=1e-10, n_restarts_optimizer=1, random_state=0
        )
        model.fit(X, (Y[:, k] - mean) / sd)
        mu, std = model.predict(held, return_std=True)
        z = (held_y[:, k] - (mean + sd * mu)) / (sd * std)
        inside.append(np.abs(z) < 2)
    return float(np.mean(inside))


class AnalyticCase(unittest.TestCase):
    """The known-good control's emulator, fitted once per class."""

    @classmethod
    def setUpClass(cls):
        cls.X, cls.Y, cls.V, cls.held, cls.held_y = control()
        cls.emulator = fit_emulator(synthetic_data(cls.X, cls.Y, cls.V), FitSettings())


class TestPrediction(AnalyticCase):
    """Calibrated predictions, the separate variance terms and conditioning."""

    def test_known_good_coverage_and_rmse(self):
        """|z| < 2 in at least 90% of 256 pairs with var_emu + nugget + V; RMSE per output below
        sqrt(0.05^2 + (0.03 x range)^2)."""
        prediction = self.emulator.predict(self.held)
        total = prediction.var_emu + prediction.nugget + NOISE_SD**2
        z = (self.held_y - prediction.mean) / np.sqrt(total)
        self.assertGreaterEqual(float(np.mean(np.abs(z) < 2)), 0.90)
        rmse = np.sqrt(np.mean((self.held_y - prediction.mean) ** 2, axis=0))
        bounds = np.sqrt(NOISE_SD**2 + (0.03 * np.array(RANGES)) ** 2)  # 0.1029, 0.0676
        self.assertTrue(np.all(rmse < bounds), f"RMSE {rmse} against {bounds}")

    def test_known_bad_noise_ignored_is_overconfident(self):
        """Ignoring the noise (alpha 1e-10, no white noise) gives |z| < 2 below 0.8 with the
        0.05 margin (measured 0.6016)."""
        self.assertLess(noise_ignored_fraction(), 0.75)

    def test_terms_are_separate_and_agree_with_the_regressor(self):
        """The mean is the regressor's; var_emu + nugget is its predictive variance (which holds
        the white-noise term), so var_emu excludes the nugget; the nugget is the fitted white
        noise in output units."""
        prediction = self.emulator.predict(self.held)
        self.assertEqual(prediction.columns, COLUMNS)
        for k, model in enumerate(self.emulator.models):
            mean, std = model.model.predict(self.held, return_std=True)
            assert_approx(prediction.mean[:, k], model.y_mean + model.y_sd * mean, abs_tol=1e-9)
            assert_approx(
                prediction.var_emu[:, k] + prediction.nugget[k],
                model.y_sd**2 * std**2,
                abs_tol=1e-9,
            )
            noise = float(model.model.kernel_.k2.noise_level) * model.y_sd**2
            assert_approx(prediction.nugget[k], noise)
        self.assertTrue(np.all(prediction.var_emu >= 0))

    def test_conditioning_reproduces_the_slice(self):
        """x2 held at 0.5: the prediction on (x0, x1) equals the full-input one at x2 = 0.5, and
        follows the analytic slice to within the RMSE bounds' 3% of each range."""
        grid = qmc.Sobol(2, scramble=True, rng=5).random(64)
        conditioned = self.emulator.predict(grid, {"x2": 0.5})
        full = np.column_stack([grid, np.full(64, 0.5)])
        direct = self.emulator.predict(full)
        np.testing.assert_array_equal(conditioned.mean, direct.mean)
        np.testing.assert_array_equal(conditioned.var_emu, direct.var_emu)
        rmse = np.sqrt(np.mean((conditioned.mean - analytic(full)) ** 2, axis=0))
        self.assertTrue(np.all(rmse < 0.03 * np.array(RANGES)), f"slice RMSE {rmse}")

    def test_known_bad_inputs_are_refused(self):
        """An unknown conditioned input, points of the wrong width, a non-finite value, and an
        unsupported column are refused."""
        with self.assertRaisesRegex(EmulatorError, "x9"):
            self.emulator.predict(self.held, {"x9": 0.5})
        with self.assertRaisesRegex(EmulatorError, re.escape("(n, 2)")):
            self.emulator.predict(self.held, {"x2": 0.5})
        self.emulator.predict(np.full((1, 3), 0.5))  # the width is right: only the NaN refuses
        with self.assertRaisesRegex(EmulatorError, "finite"):
            self.emulator.predict(np.full((1, 3), np.nan))
        with self.assertRaisesRegex(EmulatorError, "f9"):
            self.emulator.predict(self.held, columns=[("analytic", "f9")])


class TestLatentCovariance(AnalyticCase):
    """The joint posterior covariance of the latent function."""

    def test_diagonal_is_var_emu_and_matrix_is_symmetric_psd(self):
        """At 32 points: the diagonal equals var_emu (to 1e-12 relative); the matrix is exactly
        symmetric; its smallest eigenvalue is above -1e-9 times its largest."""
        points = qmc.Sobol(2, scramble=True, rng=9).random(32)
        prediction = self.emulator.predict(points, {"x1": 0.25})
        for k, column in enumerate(COLUMNS):
            covariance = self.emulator.latent_covariance(
                points, (column.statistic, column.label), {"x1": 0.25}
            )
            assert_approx(
                np.diag(covariance), prediction.var_emu[:, k], rel_tol=1e-9, abs_tol=1e-15
            )
            np.testing.assert_array_equal(covariance, covariance.T)
            eigenvalues = np.linalg.eigvalsh(covariance)
            self.assertGreater(eigenvalues.min(), -1e-9 * eigenvalues.max())

    def test_known_bad_the_nugget_is_not_in_it(self):
        """Adding the nugget would raise the diagonal above var_emu by the nugget."""
        points = self.held[:5]
        covariance = self.emulator.latent_covariance(points, ("analytic", "f1"))
        prediction = self.emulator.predict(points)
        self.assertTrue(
            np.all(np.diag(covariance) < prediction.var_emu[:, 0] + prediction.nugget[0])
            or prediction.nugget[0] == 0
        )
        assert_approx(np.diag(covariance), prediction.var_emu[:, 0], rel_tol=1e-9, abs_tol=1e-15)


class TestSaveLoad(AnalyticCase):
    """Save/load round trips exactly; any tampering or a library mismatch is refused."""

    def setUp(self):
        self.store = tmp_path(self)
        self.identity = save_emulator(self.emulator, self.store)
        self.directory = self.store / EMULATORS / self.identity

    def test_round_trip_gives_identical_predictions(self):
        loaded = load_emulator(self.store, self.identity)
        self.assertEqual(loaded.identity, self.identity)
        self.assertEqual(loaded.supported, self.emulator.supported)
        self.assertEqual(loaded.settings, self.emulator.settings)
        before, after = self.emulator.predict(self.held), loaded.predict(self.held)
        np.testing.assert_array_equal(after.mean, before.mean)
        np.testing.assert_array_equal(after.var_emu, before.var_emu)
        np.testing.assert_array_equal(after.nugget, before.nugget)

    def test_record_holds_what_the_contract_lists(self):
        """Inputs, columns, supported list, hyperparameters, nuggets, settings, model hashes,
        library versions, training and reducer-set identities; the id is its SHA-256."""
        text = (self.directory / EMULATOR_JSON).read_bytes()
        import hashlib

        self.assertEqual(hashlib.sha256(text).hexdigest(), self.identity)
        document = json.loads(text)
        self.assertEqual(document["inputs"], list(INPUTS))
        self.assertEqual(document["supported"], [["analytic", "f1"], ["analytic", "f2"]])
        self.assertEqual(set(document["libraries"]), {"scikit-learn", "joblib"})
        self.assertEqual(document["training"]["identity"], "1" * 64)
        self.assertEqual(document["reducer_set_identity"], "0" * 64)
        self.assertEqual(document["settings"]["restarts"], 1)
        model = document["models"][0]
        self.assertEqual(len(model["hyperparameters"]["length_scales"]), 3)
        self.assertEqual(
            hashlib.sha256((self.directory / model["file"]).read_bytes()).hexdigest(),
            model["sha256"],
        )

    def assert_refused_before_unpickling(self, *keys: str):
        """``load_emulator`` raises EmulatorError naming every key, without unpickling."""

        def never(*args, **kwargs):
            raise AssertionError("joblib.load called on a refused emulator")

        with mock.patch.object(multi_emulator.joblib, "load", never):
            with self.assertRaises(EmulatorError) as raised:
                load_emulator(self.store, self.identity)
        for key in keys:
            self.assertIn(key, str(raised.exception))

    def test_known_bad_a_tampered_model_file_is_refused(self):
        path = self.directory / "model-0000.joblib"
        path.write_bytes(path.read_bytes() + b"\0")
        self.assert_refused_before_unpickling(str(path))

    def test_known_bad_a_tampered_record_matching_the_model_is_refused(self):
        """A model file replaced, its recorded hash edited to match: the record's SHA-256 is no
        longer the id."""
        import hashlib

        path = self.directory / "model-0000.joblib"
        data = path.read_bytes() + b"\0"
        path.write_bytes(data)
        record = self.directory / EMULATOR_JSON
        document = json.loads(record.read_text())
        document["models"][0]["sha256"] = hashlib.sha256(data).hexdigest()
        record.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
        self.assert_refused_before_unpickling(str(record))

    def test_known_bad_a_model_changed_after_verification_is_refused(self):
        """A model file whose bytes change between the hash check and the read that unpickles it
        is refused (the check is simulated passing; the bytes read are hashed again)."""
        document = json.loads((self.directory / EMULATOR_JSON).read_text())
        recorded = {entry["file"]: entry["sha256"] for entry in document["models"]}
        path = self.directory / "model-0000.joblib"
        path.write_bytes(path.read_bytes() + b"\0")
        with mock.patch.object(
            multi_emulator, "_file_sha256", lambda model_path: recorded[model_path.name]
        ):
            self.assert_refused_before_unpickling(str(path))

    def test_known_bad_a_record_of_another_format_version_is_refused(self):
        """A record of format version 2 (written before the variance calibration; stored under
        its own SHA-256, so the id checks pass) is refused with the version message, not as a
        malformed record."""
        import hashlib

        self.assertEqual(multi_emulator.FORMAT_VERSION, 3)
        document = json.loads((self.directory / EMULATOR_JSON).read_text())
        self.assertEqual(document["format_version"], 3)
        document["format_version"] = 2
        for model in document["models"]:
            del model["calibration"], model["calibrated_nugget"]
        text = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
        identity = hashlib.sha256(text).hexdigest()
        old = self.store / EMULATORS / identity
        old.mkdir()
        (old / EMULATOR_JSON).write_bytes(text)
        with self.assertRaises(EmulatorError) as raised:
            load_emulator(self.store, identity)
        self.assertIn(str(old / EMULATOR_JSON), str(raised.exception))
        self.assertIn("version 2", str(raised.exception))

    def test_leftover_temporary_directories_are_reported_not_removed(self):
        """A .tmp-* directory left by a killed save is reported by the next save and kept."""
        leftover = self.store / EMULATORS / ".tmp-99-0123abcd"
        leftover.mkdir()
        messages = []
        self.assertEqual(save_emulator(self.emulator, self.store, messages.append), self.identity)
        self.assertEqual(len(messages), 1)
        self.assertIn(str(leftover), messages[0])
        self.assertTrue(leftover.is_dir())

    def test_known_bad_a_library_version_mismatch_is_refused(self):
        versions = {**multi_emulator.library_versions(), "scikit-learn": "0.0.1"}
        with mock.patch.object(multi_emulator, "library_versions", lambda: versions):
            self.assert_refused_before_unpickling("library versions that wrote it")

    def test_known_bad_ids_and_names(self):
        """A malformed id, an unknown id, an upper-case spelling and a disallowed file name."""
        for identity in ("nothex", "0" * 64, self.identity.upper()):
            with self.subTest(identity=identity), self.assertRaisesRegex(
                EmulatorError, re.escape(identity)
            ):
                load_emulator(self.store, identity)

    def test_saving_the_same_fit_again_keeps_one_copy(self):
        self.assertEqual(save_emulator(self.emulator, self.store), self.identity)
        self.assertEqual([p.name for p in (self.store / EMULATORS).iterdir()], [self.identity])

    def test_parallel_workers_give_the_same_emulator(self):
        """Two worker processes (each given plain arrays only) fit the same models: the same
        predictions to 1e-8 relative. Not byte for byte: linear algebra in another process may
        round differently (measured: log length scales within 1e-9, means within 1e-11), so the
        id of a parallel fit may differ from a serial one's."""
        data = synthetic_data(self.X, self.Y, self.V)
        parallel = fit_emulator(data, FitSettings(), workers=2)
        before, after = self.emulator.predict(self.held), parallel.predict(self.held)
        assert_approx(after.mean, before.mean, rel_tol=1e-8, abs_tol=1e-10)
        assert_approx(after.var_emu, before.var_emu, rel_tol=1e-6, abs_tol=1e-12)
        for serial, fitted in zip(self.emulator.models, parallel.models, strict=True):
            assert_approx(fitted.model.kernel_.theta, serial.model.kernel_.theta, abs_tol=1e-6)


class TestEnvironmentSidecar(AnalyticCase):
    """``environment.json`` beside a saved emulator: written before the rename, outside the id,
    kept from the first save of an id, and neither read nor required by a load."""

    OTHER = {"bench": {"commit": "f" * 40, "local_changes": True}, "machine": "another"}
    """A record another commit, state or machine would write."""

    def setUp(self):
        _reset_cache()
        self.addCleanup(_reset_cache)
        self.store = tmp_path(self)

    def save(self, store, record=None):
        if record is None:
            return save_emulator(self.emulator, store)
        with mock.patch.object(multi_emulator, "environment", lambda: record):
            return save_emulator(self.emulator, store)

    def test_known_good_the_sidecar_holds_the_environment_and_the_id_is_the_records(self):
        import hashlib

        identity = self.save(self.store)
        directory = self.store / EMULATORS / identity
        self.assertEqual(json.loads((directory / ENVIRONMENT_JSON).read_text()), environment())
        # The id is computed from emulator.json alone.
        self.assertEqual(
            hashlib.sha256((directory / EMULATOR_JSON).read_bytes()).hexdigest(), identity
        )
        self.assertNotIn("environment", json.loads((directory / EMULATOR_JSON).read_text()))

    def test_the_sidecar_is_in_the_directory_before_it_becomes_visible(self):
        real = os.replace
        seen = []

        def replace(source, target):
            seen.append(sorted(path.name for path in source.iterdir()))
            return real(source, target)

        with mock.patch.object(multi_emulator.os, "replace", replace):
            self.save(self.store)
        self.assertEqual(len(seen), 1)
        self.assertIn(ENVIRONMENT_JSON, seen[0])
        self.assertIn(EMULATOR_JSON, seen[0])

    def test_another_environment_gives_the_same_id_and_emulator_json(self):
        """The same fit saved by another commit, state or machine (another record): the same
        id and the same emulator.json bytes; only the sidecar differs."""
        identity = self.save(self.store)
        other_store = tmp_path(self)
        self.assertEqual(self.save(other_store, self.OTHER), identity)
        first, second = self.store / EMULATORS / identity, other_store / EMULATORS / identity
        self.assertEqual(
            (first / EMULATOR_JSON).read_bytes(), (second / EMULATOR_JSON).read_bytes()
        )
        self.assertEqual(json.loads((second / ENVIRONMENT_JSON).read_text()), self.OTHER)
        self.assertNotEqual(
            (first / ENVIRONMENT_JSON).read_bytes(), (second / ENVIRONMENT_JSON).read_bytes()
        )

    def test_known_bad_a_second_save_of_the_id_leaves_the_first_sidecar(self):
        """The second save's sidecar is discarded with its temporary directory."""
        identity = self.save(self.store)
        sidecar = self.store / EMULATORS / identity / ENVIRONMENT_JSON
        before = sidecar.read_bytes()
        self.assertEqual(self.save(self.store, self.OTHER), identity)
        self.assertEqual(sidecar.read_bytes(), before)
        self.assertEqual([p.name for p in (self.store / EMULATORS).iterdir()], [identity])

    def test_an_emulator_without_the_sidecar_loads(self):
        """An emulator written before the sidecar existed (here: the sidecar removed) loads, and
        a load never opens the sidecar."""
        identity = self.save(self.store)
        sidecar = self.store / EMULATORS / identity / ENVIRONMENT_JSON
        loaded = load_emulator(self.store, identity)
        sidecar.unlink()
        without = load_emulator(self.store, identity)
        self.assertEqual(without.identity, identity)
        np.testing.assert_array_equal(
            without.predict(self.held).mean, loaded.predict(self.held).mean
        )
        sidecar.write_text("not JSON")
        self.assertEqual(load_emulator(self.store, identity).identity, identity)


class TestSettingsAndWarnings(AnalyticCase):
    """The seed's range, the recorded worker count and the warnings a fit raises."""

    def test_seed_bounds(self):
        """0 and 2**32 - 1 are accepted; -1, 2**32 and a boolean are refused."""
        FitSettings(seed=0)
        FitSettings(seed=2**32 - 1)
        for seed in (-1, 2**32, True):
            with self.subTest(seed=seed), self.assertRaisesRegex(EmulatorError, f"seed.*{seed}"):
                FitSettings(seed=seed)

    def test_workers_are_recorded_beside_the_settings(self):
        """The record's settings name the worker count, and a load gives it back."""
        store = tmp_path(self)
        emulator = fit_emulator(synthetic_data(self.X, self.Y, self.V), FitSettings(), workers=2)
        identity = save_emulator(emulator, store)
        document = json.loads((store / EMULATORS / identity / EMULATOR_JSON).read_text())
        self.assertEqual(document["settings"]["workers"], 2)
        self.assertEqual(load_emulator(store, identity).workers, 2)
        self.assertEqual(self.emulator.workers, 1)

    def test_a_worker_limits_its_threads(self):
        """The Pool initializer limits every BLAS and OpenMP pool of the process it runs in."""
        from threadpoolctl import threadpool_info

        multi_emulator._limit_threads(1)
        try:
            self.assertTrue(all(pool["num_threads"] == 1 for pool in threadpool_info()))
        finally:
            multi_emulator._THREAD_LIMITS.restore_original_limits()

    def test_other_warnings_are_re_emitted_and_convergence_ones_counted(self):
        """A UserWarning raised during the fit reaches the caller; a ConvergenceWarning is counted,
        not re-emitted."""
        original = GaussianProcessRegressor.fit

        def noisy(model, X, y):
            warnings.warn("a fit-time note", UserWarning, stacklevel=1)
            warnings.warn("not converged", ConvergenceWarning, stacklevel=1)
            return original(model, X, y)

        with mock.patch.object(GaussianProcessRegressor, "fit", noisy):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                fit = multi_emulator.fit_column(
                    self.X, self.Y[:, 0], self.V[:, 0], FitSettings(restarts=0)
                )
        categories = [warning.category for warning in caught]
        self.assertIn(UserWarning, categories)
        self.assertNotIn(ConvergenceWarning, categories)
        self.assertGreaterEqual(fit.convergence_warnings, 1)


def run_data(X, Y, V, sets, keys=None) -> TrainingData:
    """Training data whose rows carry run records (no store: identities are placeholders): row i
    is a row of set ``sets[i]`` (row ids numbered within each set), of run ``keys[i]`` (by default
    a run of its own); the sets in first-appearance order, so the last is the calibration set."""
    X = np.asarray(X, dtype=np.float64)
    Y = np.asarray(Y, dtype=np.float64).reshape(len(X), -1)
    V = np.asarray(V, dtype=np.float64).reshape(Y.shape)
    keys = keys if keys is not None else [f"k{i:05d}" for i in range(len(X))]
    counts: dict = {}
    runs = []
    for key, name in zip(keys, sets, strict=True):
        runs.append(TrainingRun(key, name, f"{name}-{counts.get(name, 0):04d}"))
        counts[name] = counts.get(name, 0) + 1
    width = Y.shape[1]
    return TrainingData(
        sets=tuple(dict.fromkeys(sets)),
        inputs=tuple(f"x{d}" for d in range(X.shape[1])),
        X=X,
        Y=Y,
        V=V,
        columns=tuple(TargetColumn(f"c{k}", "scaled", "scaled", None, None) for k in range(width)),
        runs=tuple(runs),
        excluded=(),
        supported=(True,) * width,
        unsupported=(),
        floored=(0,) * width,
        reducer_set_identity="0" * 64,
        code={},
        identity="1" * 64,
    )


def fixed_kernel(constant: float, length: float, nugget: float, dims: int = 1):
    """The emulator's kernel form with every hyperparameter fixed (no optimisation)."""
    return ConstantKernel(constant, "fixed") * Matern(
        np.full(dims, length), "fixed", nu=2.5
    ) + WhiteKernel(nugget, "fixed")


def fixed_fit(X, y, noise, kernel) -> GaussianProcessRegressor:
    """A regressor with fixed hyperparameters and the per-row noise ``noise`` as its ``alpha``, as
    ``fit_column`` passes ``V / sd_y^2`` (here y is not standardised: sd_y is 1)."""
    model = GaussianProcessRegressor(
        kernel, alpha=np.asarray(noise, dtype=np.float64), optimizer=None, normalize_y=False
    )
    return model.fit(np.asarray(X, dtype=np.float64), np.asarray(y, dtype=np.float64))


CLOSED_X = np.array([0.05, 0.2, 0.33, 0.4, 0.47, 0.6, 0.71, 0.85, 0.95])[:, None]
CLOSED_Y = np.array([0.3, -0.2, 0.5, 0.9, 0.9, -0.4, 0.1, 0.6, -0.3])
CLOSED_N = np.array([0.002, 0.003, 0.0015, 0.0025, 0.0025, 0.001, 0.002, 0.003, 0.001])
CLOSED_BLOCKS = ([0], [1], [2], [3, 4], [5], [6], [7], [8])
"""The closed-form controls' one-input case: nine rows, rows 3 and 4 one run (the same output and
noise at two inert values), the others a run each."""

CLOSED_KERNEL = fixed_kernel(1.3, 0.25, 1e-3)
"""Its fixed kernel: constant 1.3, length scale 0.25, nugget 1e-3."""


def refit_without(X, y, n, block):
    """The residuals and latent-plus-nugget variances of ``block``'s rows predicted by a refit on
    every other row (the same kernel and per-row noise): the independent answer. scikit-learn's
    predictive covariance evaluates the kernel with its white-noise term, so its diagonal is the
    latent variance plus the nugget, without the rows' own noise."""
    rest = [i for i in range(len(y)) if i not in block]
    model = fixed_fit(X[rest], y[rest], n[rest], CLOSED_KERNEL)
    mean, covariance = model.predict(X[block], return_cov=True)
    return y[block] - mean, np.diag(covariance)


class TestLeaveOneRunOut(unittest.TestCase):
    """The closed-form leave-one-run-out terms against direct refits."""

    def test_known_good_closed_form_equals_direct_refits(self):
        """Each run's residuals and latent-plus-nugget variances from the fitted model's ``L_``
        and ``alpha_`` equal a refit without that run's rows, to 1e-10 (the two-row run left out
        whole)."""
        model = fixed_fit(CLOSED_X, CLOSED_Y, CLOSED_N, CLOSED_KERNEL)
        terms = leave_one_run_out(model, CLOSED_BLOCKS)
        for block, (e, s2) in zip(CLOSED_BLOCKS, terms, strict=True):
            with self.subTest(block=block):
                residual, variance = refit_without(CLOSED_X, CLOSED_Y, CLOSED_N, block)
                assert_approx(e, residual, abs_tol=1e-10)
                assert_approx(s2, variance, abs_tol=1e-10)
                self.assertTrue(np.all(variance > 0))

    def test_known_bad_a_duplicated_run_left_out_row_by_row(self):
        """Run 5 duplicated as two rows (the same input, output and noise): leaving out one row at
        a time keeps its copy, which predicts it almost exactly (the wrong answer, from direct
        refits); the run's block residual is the refit without both rows, and far from it."""
        X = np.insert(CLOSED_X, 6, CLOSED_X[5], axis=0)
        y, n = np.insert(CLOSED_Y, 6, CLOSED_Y[5]), np.insert(CLOSED_N, 6, CLOSED_N[5])
        model = fixed_fit(X, y, n, CLOSED_KERNEL)
        ((e, _),) = leave_one_run_out(model, [[5, 6]])
        loro, _ = refit_without(X, y, n, [5, 6])
        row_wise = np.array([refit_without(X, y, n, [row])[0][0] for row in (5, 6)])
        self.assertTrue(np.all(np.abs(row_wise) < 0.05 * np.abs(loro)), f"{row_wise} {loro}")
        assert_approx(e, loro, abs_tol=1e-10)
        self.assertTrue(np.all(np.abs(e - row_wise) > 0.5 * np.abs(loro)))
        # Given one-row blocks, the same formula gives the row-wise answer: the block is what
        # keeps a run's copies out of its own prediction.
        single = leave_one_run_out(model, [[5], [6]])
        assert_approx(np.array([term[0][0] for term in single]), row_wise, abs_tol=1e-10)


MAPPING_SD = 2.0
MAPPING_KERNEL = fixed_kernel(1.0, 0.2, 1e-3)
"""The index-mapping control's standardisation (sd_y 2, so output units differ from the
regressor's) and fixed kernel."""


def mapping_case():
    """Training rows whose data order and the regressor's finite-row order differ.

    Set ``old``: a NaN row first, eight one-row runs, and run ``x``'s first row at input 0.50.
    Set ``new``: a NaN row (run ``n``), run ``x``'s second row at 0.51 (a run spanning both sets),
    run ``m``'s two rows (``new-0002`` and ``new-0003``, one run in the set) and 32 one-row runs.
    A run's rows share its output (``2 sin(2 pi u)`` at its first row's input, run ``x`` offset by
    1.5 so it stands off its neighbours, none of which lies within 0.06 of its inputs) and its
    noise. Returns the data and the regressor (fixed
    kernel, fitted on the standardised finite values with ``alpha = V / sd_y^2``).
    """
    rng = np.random.default_rng(5)
    keys = ["o-nan"] + [f"o{i}" for i in range(8)] + ["x", "n", "x", "m", "m"]
    keys += [f"s{i:02d}" for i in range(32)]
    sets = ["old"] * 10 + ["new"] * 36
    x = rng.uniform(0.0, 0.88, len(keys))
    x = np.where(x < 0.44, x, x + 0.12)  # every other row outside [0.44, 0.56]
    x[keys.index("x")], x[len(keys) - 1 - keys[::-1].index("x")] = 0.50, 0.51
    first = {key: x[keys.index(key)] for key in keys}
    by_key = {
        key: (2 * np.sin(2 * np.pi * first[key]) + 1.5 * (key == "x"), rng.uniform(4e-4, 1.2e-3))
        for key in keys
    }
    Y = np.array([by_key[key][0] for key in keys])
    V = np.array([by_key[key][1] for key in keys])
    Y[keys.index("o-nan")] = Y[keys.index("n")] = np.nan
    V[~np.isfinite(Y)] = np.nan
    data = run_data(x[:, None], Y, V, sets, keys)
    finite = np.isfinite(Y)
    standard = Y[finite] / MAPPING_SD
    model = fixed_fit(x[finite, None], standard, V[finite] / MAPPING_SD**2, MAPPING_KERNEL)
    return data, model


def mapping_refit(data, leave_out, at):
    """The output-unit residual and latent-plus-nugget variance at data row ``at`` from a refit on
    the finite rows other than ``leave_out`` (data row indices): the independent answer."""
    Y, V, X = data.Y[:, 0], data.V[:, 0], data.X
    rest = [i for i in range(len(Y)) if np.isfinite(Y[i]) and i not in leave_out]
    model = fixed_fit(X[rest], Y[rest] / MAPPING_SD, V[rest] / MAPPING_SD**2, MAPPING_KERNEL)
    mean, covariance = model.predict(X[[at]], return_cov=True)
    return MAPPING_SD * (Y[at] / MAPPING_SD - mean[0]), MAPPING_SD**2 * covariance[0, 0]


class TestCalibrateColumnMapping(unittest.TestCase):
    """``calibrate_column`` maps data rows to the regressor's finite rows, forms each calibration
    run's block from its rows in every set, takes one row per run and skips NaN rows; its LORO
    terms (captured where they enter :func:`fit_variance_scale`) equal direct refits."""

    @classmethod
    def setUpClass(cls):
        cls.data, cls.model = mapping_case()
        keys = [run.key for run in cls.data.runs]
        cls.keys = keys
        rows = multi_emulator._calibration_rows(cls.data, "new")
        with mock.patch.object(
            multi_emulator, "fit_variance_scale", wraps=multi_emulator.fit_variance_scale
        ) as spy:
            cls.calibration = calibrate_column(cls.model, cls.data, 0, MAPPING_SD, "new", rows)
        cls.e, cls.s2, cls.V, _ = spy.call_args.args

    def test_rows_used(self):
        """34 runs of ``new`` with a value: ``x``'s row in the set, ``m``'s first row and the 32
        one-row runs; not the NaN row of run ``n`` nor ``m``'s second row."""
        keys = self.keys
        x_new = len(keys) - 1 - keys[::-1].index("x")
        m_first, m_second = keys.index("m"), keys.index("m") + 1
        expected = (x_new, m_first) + tuple(range(14, 46))
        self.assertEqual(self.calibration.rows, expected)
        self.assertEqual(self.calibration.finite_rows, 34)
        self.assertEqual(self.calibration.dropped, ())
        self.assertNotIn(keys.index("n"), self.calibration.rows)
        self.assertNotIn(m_second, self.calibration.rows)
        self.assertEqual(self.data.runs[m_first].row_id, "new-0002")
        np.testing.assert_array_equal(self.V, self.data.V[list(expected), 0])

    def test_known_good_terms_equal_refits_without_each_runs_rows(self):
        keys = self.keys
        for k, row in enumerate(self.calibration.rows):
            block = [i for i, key in enumerate(keys) if key == keys[row]]
            with self.subTest(row=row, block=block):
                residual, variance = mapping_refit(self.data, block, row)
                assert_approx(self.e[k], residual, abs_tol=1e-10)
                assert_approx(self.s2[k], variance, abs_tol=1e-10)

    def test_known_bad_the_cross_set_run_left_out_row_by_row(self):
        """Run ``x``: leaving out only its calibration row keeps its row in ``old`` at a nearby
        input, which predicts it closely (the row-wise answer, from a direct refit); the block
        answer leaves out both and differs from it by more than half its size (measured: block
        1.6255, row-wise 0.3626)."""
        row = self.calibration.rows[0]
        both = [i for i, key in enumerate(self.keys) if key == "x"]
        self.assertEqual(len(both), 2)
        block, _ = mapping_refit(self.data, both, row)
        row_wise, _ = mapping_refit(self.data, [row], row)
        assert_approx(self.e[0], block, abs_tol=1e-10)
        self.assertGreater(abs(self.e[0] - row_wise), 0.5 * abs(block), (block, row_wise))


PRIOR_RUNS = 400
PRIOR_TOLERANCE = 4 * math.sqrt(2 / PRIOR_RUNS)
"""The prior-draw control's runs and its relative tolerance on the scale. For a GP that describes
its data, each standardised LORO residual ``e / sqrt(s^2 + V)`` is a standard normal, so
``f(1) = mean e^2 / (s^2 + V)`` has a relative standard deviation of ``sqrt(2 / n)`` (independent
terms; 0.0707 at 400). Near the root ``lambda - 1 = (f(1) - 1) / w`` with ``w`` the mean share of
``s^2`` in ``s^2 + V``, here about 0.98, so four standard deviations are 0.283 (measured over seeds
0-7: sd 0.07)."""


class TestScaleOnPriorDraws(unittest.TestCase):
    """A fixed kernel and data drawn from its own prior (latent plus nugget, then each run's own
    noise V): the scale is 1 within :data:`PRIOR_TOLERANCE`, and 4 with the prior draw doubled."""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(0)
        cls.kernel = fixed_kernel(1.0, 0.3, 0.05, dims=2)
        cls.X = rng.uniform(size=(PRIOR_RUNS, 2))
        prior = cls.kernel.k1(cls.X) + 0.05 * np.eye(PRIOR_RUNS)
        cls.draw = np.linalg.cholesky(prior) @ rng.standard_normal(PRIOR_RUNS)
        cls.V = np.full(PRIOR_RUNS, 1e-3)
        cls.noise = rng.standard_normal(PRIOR_RUNS) * np.sqrt(cls.V)

    def scale(self, factor: float):
        y = factor * self.draw + self.noise
        data = run_data(self.X, y, self.V, ["draw"] * PRIOR_RUNS)
        model = fixed_fit(self.X, y, self.V, self.kernel)
        return calibrate_column(model, data, 0, 1.0, "draw", list(range(PRIOR_RUNS)))

    def test_known_good_scale_near_1(self):
        """Measured 0.8946 at seed 0."""
        calibration = self.scale(1.0)
        self.assertEqual(calibration.flag, SOLVED)
        self.assertLess(abs(calibration.scale - 1.0), PRIOR_TOLERANCE, calibration)
        self.assertEqual(calibration.rows, tuple(range(PRIOR_RUNS)))

    def test_known_bad_a_doubled_draw_needs_4(self):
        """The prior draw doubled, V unchanged: its variance is 4 times the kernel's, so the scale
        is near 4 (measured 3.6019, 0.90 of 4)."""
        calibration = self.scale(2.0)
        self.assertEqual(calibration.flag, SOLVED)
        self.assertLess(abs(calibration.scale / 4.0 - 1.0), PRIOR_TOLERANCE, calibration)


class TestBracketRule(unittest.TestCase):
    """:func:`fit_variance_scale` on arrays, and the too-few-runs rule through ``fit_emulator``."""

    ROWS = 40

    def test_known_good_the_root_with_no_noise_is_the_mean_ratio(self):
        """With V = 0, f(lambda) = mean(e^2 / s^2) / lambda, so the root is mean(e^2 / s^2)."""
        rng = np.random.default_rng(3)
        e, s2 = rng.normal(0, 1.5, self.ROWS), rng.uniform(0.5, 2.0, self.ROWS)
        scale, flag, f_at_1, kept = fit_variance_scale(e, s2, np.zeros(self.ROWS), 1.0)
        self.assertEqual(flag, SOLVED)
        assert_approx(scale, float(np.mean(e**2 / s2)), rel_tol=1e-9)
        assert_approx(f_at_1, float(np.mean(e**2 / s2)), rel_tol=1e-12)
        self.assertTrue(np.all(kept))

    def test_counting_noise_leaves_the_scale_undetermined(self):
        """A Poisson count over 240 runs of three inputs, log10 of its mean 2.5 + (x0 - 0.5) +
        0.6 sin(3 x1) - 0.4 (x2 - 0.5)^2 (124 to 3,801 objects), trained as log10 of the count with
        the variance LOG10E^2 / count. The counting variance dominates the residuals, so f hardly
        depends on the scale, and at this seed f(LAMBDA_MIN) <= 1 (a bound would put the emulator's
        sd 30 times below the fitted one): the scale stays 1, flagged undetermined."""
        X = qmc.Sobol(3, scramble=True, rng=0).random(256)[:240]
        rng = np.random.default_rng(100)
        log_mean = 2.5 + (X[:, 0] - 0.5) + 0.6 * np.sin(3 * X[:, 1]) - 0.4 * (X[:, 2] - 0.5) ** 2
        counts = rng.poisson(10**log_mean)
        self.assertEqual((counts.min(), counts.max()), (124, 3801))
        data = run_data(X, np.log10(counts), LOG10E**2 / counts, ["a"] * 240)
        model = fit_emulator(data, FitSettings(restarts=0)).models[0]
        self.assertEqual((model.scale, model.calibration.flag), (1.0, UNDETERMINED))

    def test_known_bad_residuals_too_large_give_upper(self):
        """e = 100, s^2 = 1, V = 0.01: f(LAMBDA_MAX) = 1e4 / 1000.01 >= 1."""
        rows = np.ones(self.ROWS)
        scale, flag, _, _ = fit_variance_scale(100 * rows, rows, 0.01 * rows, 1.0)
        self.assertEqual((scale, flag), (LAMBDA_MAX, UPPER))

    def test_fewer_rows_than_the_minimum_keep_1(self):
        rows = np.ones(CALIBRATION_MIN_ROWS - 1)
        scale, flag, _, _ = fit_variance_scale(100 * rows, rows, rows, 1.0)
        self.assertEqual((scale, flag), (1.0, TOO_FEW_ROWS))

    def test_a_row_without_usable_variance_is_dropped_and_a_real_v_kept(self):
        """Forty rows with e^2 = 2 (s^2 + V) give 2. A row with s^2 = 0 and V at the floor is
        dropped (its e^2 / V of 1e10 would force upper); a row with s^2 = 0 and a real V is kept,
        and its term e^2 / V counts at every lambda. Known-bad: the floored row with V just above
        the dropping multiple (11 x the floor) is kept and forces upper."""
        base_e, base_s2, base_v = np.full(40, 2.0), np.full(40, 1.5), np.full(40, 0.5)
        e = np.append(base_e, [1.0, 0.5])
        s2 = np.append(base_s2, [0.0, 0.0])
        V = np.append(base_v, [VARIANCE_FLOOR, 0.5])
        scale, flag, _, kept = fit_variance_scale(e, s2, V, 1.0)
        self.assertEqual(flag, SOLVED)
        np.testing.assert_array_equal(kept, [True] * 40 + [False, True])
        # Independent root of the 41 kept rows: 40 x 4 / (1.5 lambda + 0.5) + 0.25 / 0.5 = 41.
        assert_approx(scale, (160 / 40.5 - 0.5) / 1.5, rel_tol=1e-9)
        V[40] = 11 * VARIANCE_FLOOR
        scale, flag, _, kept = fit_variance_scale(e, s2, V, 1.0)
        self.assertEqual((scale, flag), (LAMBDA_MAX, UPPER))
        self.assertTrue(np.all(kept))

    def test_a_column_with_too_few_calibration_runs_keeps_1_and_says_why(self):
        """Forty rows, the newest set twenty of them: the scale is 1, flagged and explained."""
        X = qmc.Sobol(3, scramble=True, rng=2).random(64)[:40]
        rng = np.random.default_rng(1)
        Y = analytic(X)[:, :1] + rng.normal(0.0, NOISE_SD, (40, 1))
        data = run_data(X, Y, np.full((40, 1), NOISE_SD**2), ["old"] * 20 + ["new"] * 20)
        model = fit_emulator(data, FitSettings(restarts=0)).models[0]
        self.assertEqual((model.scale, model.calibration.flag), (1.0, TOO_FEW_ROWS))
        self.assertEqual(model.calibration.set, "new")
        self.assertEqual(model.calibration.finite_rows, 20)
        self.assertIn(f"fewer than {CALIBRATION_MIN_ROWS}", model.calibration.reason)

    def test_known_bad_an_unlisted_calibration_set_is_refused(self):
        X = qmc.Sobol(3, scramble=True, rng=2).random(8)
        data = run_data(X, analytic(X)[:, :1], np.full((8, 1), 1e-4), ["old"] * 8)
        with self.assertRaises(EmulatorError) as raised:
            fit_emulator(data, FitSettings(restarts=0), calibrate_set="other")
        self.assertIn("--calibrate-set 'other'", str(raised.exception))


SUB_LOW, SUB_SIDE = 0.55, 0.39
"""The sub-box: [0.55, 0.94] in each of three inputs, 0.39^3 = 0.0593 of the volume."""

SUB_SCATTER, SUB_NOISE = 0.3, 0.002
"""The sub-box control's scatter (part of the function, so scaled by its amplitude, and not
declared: the nugget absorbs it) and its declared counting noise's standard deviation."""

SUB_COVERAGE_TOLERANCE = 0.075
"""The sub-box control's tolerance on the |z| < 2 coverage about 0.95 over its 256 hold-outs: four
binomial standard deviations at P(|Z| < 2) = 0.9545, 4 sqrt(0.9545 x 0.0455 / 256) = 0.052, plus
the shift one standard deviation of the scale moves it by (the scale rests on 64 runs, relative sd
sqrt(2 / 64) = 0.18, so the sd by 0.087 and the coverage to P(|Z| < 2 x 0.913) = 0.932): 0.074,
rounded to 0.075."""


def sub_box_inside(X: np.ndarray) -> np.ndarray:
    return np.all((X >= SUB_LOW) & (X <= SUB_LOW + SUB_SIDE), axis=1)


def sub_box_function(X: np.ndarray, scatter: np.ndarray) -> np.ndarray:
    """A smooth function plus its scatter, times an amplitude of 1 in the box and 1/3 inside the
    sub-box (a product of logistic steps of width 0.1 placed just outside its faces, so it is 1/3
    to 0.25% everywhere inside)."""
    base = 0.5 * np.sin(2 * np.pi * X[:, 0]) + X[:, 1] ** 2 + np.cos(np.pi * X[:, 2])
    width = 0.1

    def step(t):
        return 1 / (1 + np.exp(-6 * t / width))

    low, high = SUB_LOW - width, SUB_LOW + SUB_SIDE + width
    weight = np.prod(step(X - low) * step(high - X), axis=1)
    return (1 - (2 / 3) * weight) * (base + SUB_SCATTER * scatter)


def scaled(emulator, scale: float):
    """``emulator`` with every column's variance scale replaced by ``scale``."""
    models = tuple(
        dataclasses.replace(m, calibration=dataclasses.replace(m.calibration, scale=scale))
        for m in emulator.models
    )
    return dataclasses.replace(emulator, models=models)


def group_measures(emulator, X, Y, V):
    """The validation measures of one-column hold-outs (no sigma, cut 3), as validation computes
    them: the group's sharpness and coverage."""
    prediction = emulator.predict(X)
    zeros = np.zeros(1)
    measures = compute_measures(
        prediction.columns,
        Y,
        V,
        prediction.mean,
        prediction.var_emu,
        prediction.nugget,
        zeros,
        zeros,
        3.0,
    )
    return measures.groups[0]


class TestSubBoxWave(unittest.TestCase):
    """A box design (128 runs) and a newer wave of 64 runs inside a sub-box of 6% of the volume,
    where the function's amplitude (and its scatter's) is a third of the box's. The fit's nugget
    is sized for the whole box, so inside the sub-box the variance is too large; the scale fitted
    on the wave brings it down. Seed 0; measured over seeds 0-5: sharpness inside 1.41-2.17
    unscaled and 0.79-1.05 scaled, coverage 0.898-0.965."""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(0)
        box = qmc.Sobol(3, scramble=True, rng=100).random(128)
        wave = SUB_LOW + SUB_SIDE * qmc.Sobol(3, scramble=True, rng=200).random(64)
        X = np.vstack([box, wave])
        Y = sub_box_function(X, rng.standard_normal(192)) + rng.normal(0, SUB_NOISE, 192)
        cls.V = np.full((192, 1), SUB_NOISE**2)
        data = run_data(X, Y, cls.V, ["box"] * 128 + ["wave"] * 64)
        cls.emulator = fit_emulator(data, FitSettings(restarts=1))
        cls.model = cls.emulator.models[0]
        inside = SUB_LOW + SUB_SIDE * qmc.Sobol(3, scramble=True, rng=300).random(256)
        outside = qmc.Sobol(3, scramble=True, rng=400).random(1024)
        outside = outside[~sub_box_inside(outside)][:256]
        cls.held = {}
        for name, points in (("inside", inside), ("outside", outside)):
            values = sub_box_function(points, rng.standard_normal(256))
            values = values + rng.normal(0, SUB_NOISE, 256)
            cls.held[name] = (points, values[:, None], np.full((256, 1), SUB_NOISE**2))

    def test_the_scale_is_fitted_on_the_wave(self):
        calibration = self.model.calibration
        self.assertEqual((calibration.set, calibration.flag), ("wave", SOLVED))
        self.assertEqual(calibration.rows, tuple(range(128, 192)))
        self.assertLess(calibration.scale, 1.0)
        self.assertLess(calibration.f_at_1, 1.0)  # f decreases through 1 at the scale

    def test_known_bad_unscaled_the_sub_box_is_overcautious(self):
        group = group_measures(scaled(self.emulator, 1.0), *self.held["inside"])
        self.assertGreater(group.sharpness.value, 1.3)

    def test_known_good_scaled_the_sub_box_is_calibrated(self):
        group = group_measures(self.emulator, *self.held["inside"])
        self.assertGreaterEqual(group.sharpness.value, 0.7)
        self.assertLessEqual(group.sharpness.value, 1.3)
        self.assertLess(abs(group.coverage.value - 0.95), SUB_COVERAGE_TOLERANCE)

    def test_information_outside_the_sub_box(self):
        """Information only, no threshold: the scale fitted on the wave, applied outside the
        sub-box, makes the emulator sharper (overconfident) there than inside."""
        inside = group_measures(self.emulator, *self.held["inside"]).sharpness.value
        outside = group_measures(self.emulator, *self.held["outside"])
        print(
            f"\n  sub-box wave, scale {self.model.scale:.4f}: sharpness inside {inside:.3f}, "
            f"outside {outside.sharpness.value:.3f} (coverage outside {outside.coverage.value:.3f})"
        )

    def test_the_scale_multiplies_the_latent_and_nugget_variances_only(self):
        """Against the same model with the scale set to 1: the mean is the same to the bit; the
        latent variance, its covariance and the nugget are the scale times the unscaled ones."""
        points = self.held["inside"][0][:32]
        unscaled = scaled(self.emulator, 1.0)
        before, after = unscaled.predict(points), self.emulator.predict(points)
        scale = self.model.scale
        np.testing.assert_array_equal(after.mean, before.mean)
        assert_approx(after.var_emu, scale * before.var_emu, rel_tol=1e-12, abs_tol=0)
        assert_approx(after.nugget, scale * before.nugget, rel_tol=1e-12, abs_tol=0)
        column = ("scaled", "c0")
        assert_approx(
            self.emulator.latent_covariance(points, column),
            scale * unscaled.latent_covariance(points, column),
            rel_tol=1e-12,
            abs_tol=1e-300,
        )
        assert_approx(self.model.nugget, scale * self.model.raw_nugget, rel_tol=1e-15)

    def test_the_record_keeps_the_raw_nugget_and_the_calibration_round_trips(self):
        store = tmp_path(self)
        identity = save_emulator(self.emulator, store)
        document = json.loads((store / EMULATORS / identity / EMULATOR_JSON).read_text())
        entry = document["models"][0]
        self.assertEqual(document["format_version"], 3)
        self.assertEqual(entry["nugget"], self.model.raw_nugget)
        self.assertEqual(entry["calibrated_nugget"], self.model.nugget)
        self.assertEqual(entry["calibration"], self.model.calibration.as_json())
        self.assertEqual(entry["calibration"]["lambda"], self.model.scale)
        loaded = load_emulator(store, identity)
        self.assertEqual(loaded.models[0].calibration, self.model.calibration)
        points = self.held["inside"][0]
        before, after = self.emulator.predict(points), loaded.predict(points)
        np.testing.assert_array_equal(after.mean, before.mean)
        np.testing.assert_array_equal(after.var_emu, before.var_emu)
        np.testing.assert_array_equal(after.nugget, before.nugget)


class TestEmulateCommand(HandStoreCase):
    """``mimic-bench.py emulate`` on test_training's fixture store."""

    def main(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["emulate", "--spec", str(self.spec_path), *arguments]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = cli.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_known_good_fits_saves_and_prints(self):
        status, out, err = self.main("--train", "a,b", "--restarts", "0")
        self.assertEqual(status, 0, err)
        identity = out.split("emulator ")[1].split()[0]
        emulator = load_emulator(self.store, identity)
        document = json.loads((self.store / EMULATORS / identity / EMULATOR_JSON).read_text())
        self.assertEqual(document["training"]["sets"], ["a", "b"])
        self.assertEqual(document["training"]["keys"], sorted(document["training"]["keys"]))
        self.assertEqual(len(document["training"]["keys"]), 2)
        self.assertIn("unsupported columns (4):", out)
        self.assertIn("mf [9.2, 9.3): constant", out)
        self.assertIn("dens snap002: sparse", out)
        self.assertIn("frac snap003: 3 variance(s) floored", out)
        self.assertIn("excluded b b-0000", out)
        self.assertEqual(len(emulator.models), 14 - 4)  # 3 + 3 + 2 + 3 + 1 + 2 columns
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_known_bad_refused_inputs_exit_1(self):
        for arguments, fragment in (
            (("--train", "zz"), "'zz'"),
            (("--train", "a,a"), "'a'"),
            (("--train", ""), "''"),
        ):
            with self.subTest(arguments=arguments):
                status, _, err = self.main(*arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)

    def test_known_good_the_scales_are_reported_and_recorded_per_calibration_set(self):
        """By default the last training set calibrates (b, which has no usable run here); with
        --calibrate-set a, set a (two runs). Either way each column keeps 1 for want of runs, the
        record says so and the report gives each statistic's median, range and flag counts."""
        for arguments, name, runs in ((), "b", 0), (("--calibrate-set", "a"), "a", 2):
            with self.subTest(calibrate_set=name):
                status, out, err = self.main("--train", "a,b", "--restarts", "0", *arguments)
                self.assertEqual(status, 0, err)
                identity = out.split("emulator ")[1].split()[0]
                path = self.store / EMULATORS / identity / EMULATOR_JSON
                for entry in json.loads(path.read_text())["models"]:
                    calibration = entry["calibration"]
                    self.assertEqual(calibration["set"], name)
                    self.assertEqual(calibration["flag"], TOO_FEW_ROWS)
                    self.assertEqual(calibration["lambda"], 1.0)
                    self.assertLessEqual(calibration["finite_rows"], runs)
                    self.assertEqual(entry["calibrated_nugget"], entry["nugget"])
                self.assertIn(f"variance scales (fitted on set '{name}'", out)
                self.assertIn(
                    "  multi: median 1, range [1, 1] over 3 column(s); solved 0, undetermined 0, "
                    "upper 0, too_few_rows 3",
                    out,
                )

    def test_known_bad_an_unlisted_calibration_set_exits_1_before_any_fit(self):
        """--calibrate-set naming a set not among --train's is refused once the training data is
        read, and no column's fit starts."""
        with mock.patch.object(
            multi_emulator, "fit_column", side_effect=AssertionError("a fit started")
        ):
            status, out, err = self.main("--train", "a", "--calibrate-set", "b")
        self.assertEqual(status, 1, err)
        self.assertIn("--calibrate-set 'b'", err)
        self.assertIn("['a']", err)
        self.assertNotIn("fitted", out)
        self.assertFalse((self.store / EMULATORS).exists())
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_known_bad_no_supported_column_exits_1(self):
        """K1 stored with K0's values: every column is constant or sparse, so nothing can be
        fitted."""
        self.write_runs(k1=stored_k0())
        status, _, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 1, err)
        self.assertIn("unsupported", err)
        self.assertFalse((self.store / EMULATORS).exists())

    def test_known_bad_a_store_that_does_not_exist_exits_1(self):
        raw = analytic_spec_raw()
        raw["store"] = "no-such-store"
        self.spec_path = self.write(raw, "spec.yaml")
        status, _, err = self.main("--train", "a")
        self.assertEqual(status, 1)
        self.assertIn("no-such-store", err)

    def test_a_default_fit_records_no_options_and_a_non_default_one_records_them(self):
        """``_training_record`` of default data has the keys it always had; ``--min-finite-
        fraction`` is recorded under ``training.options`` and the emulator re-reads as it."""
        keys = {"identity", "sets", "runs", "keys", "excluded", "code"}
        self.assertEqual(set(multi_emulator._training_record(self.data())), keys)
        status, out, err = self.main(
            "--train", "a,b", "--restarts", "0", "--min-finite-fraction", "0.3"
        )
        self.assertEqual(status, 0, err)
        identity = out.split("emulator ")[1].split()[0]
        record = json.loads((self.store / EMULATORS / identity / EMULATOR_JSON).read_text())
        self.assertEqual(record["training"]["options"], {"min_finite_fraction": 0.3})
        self.assertEqual(set(record["training"]) - {"options"}, keys)
        self.assertNotIn("dens snap002: sparse", out)

    def test_known_bad_a_refused_fraction_exits_1(self):
        for value in ("0", "1.2", "nan", "abc"):
            with self.subTest(value=value):
                status, out, err = self.main("--train", "a", "--min-finite-fraction", value)
                self.assertEqual(status, 1, err)
                self.assertIn("--min-finite-fraction", err)
                self.assertFalse((self.store / EMULATORS).exists())

    def test_known_bad_the_fraction_with_emulator_is_the_form_error(self):
        for value in ("0.5", "abc"):
            with self.subTest(value=value):
                status, _, err = self.main("--emulator", "0" * 64, "--min-finite-fraction", value)
                self.assertEqual(status, 1, err)
                self.assertIn("--min-finite-fraction", err)
                self.assertIn("--train", err)

    def saved_record(self, out: str) -> tuple[str, dict]:
        """The id and ``emulator.json`` of the emulator ``out`` reports saved."""
        identity = out.split("emulator ")[1].split()[0]
        return identity, json.loads((self.store / EMULATORS / identity / EMULATOR_JSON).read_text())

    def test_known_good_a_floored_fit_records_and_prints_its_floored_columns(self):
        """K1's empty mf [9.1, 9.2) is floored in one row: the rule and the column are printed and
        recorded with the option; without the flag neither is printed or recorded."""
        self.write_floor_runs()
        rule = "empty bins trained as count-floored upper bounds"
        status, out, err = self.main("--train", "a,b", "--restarts", "0", "--floor-empty")
        self.assertEqual(status, 0, err)
        self.assertIn(f"{rule}: log10(1 / (volume x width)), the variance of one object\n", out)
        self.assertIn("\n  mf [9.1, 9.2): 1 empty value(s) floored\n", out)
        _, record = self.saved_record(out)
        self.assertEqual(record["training"]["options"], {"floor_empty": True})
        self.assertEqual(
            record["training"]["count_floored"],
            [{"statistic": "mf", "label": "[9.1, 9.2)", "count": 1}],
        )
        status, out, err = self.main("--train", "a,b", "--restarts", "0")
        self.assertEqual(status, 0, err)
        self.assertNotIn(rule, out)
        self.assertNotIn("empty value(s) floored", out)
        self.assertNotIn("count_floored", self.saved_record(out)[1]["training"])

    def test_both_options_are_recorded_in_one_mapping(self):
        self.write_floor_runs()
        status, out, err = self.main(
            "--train", "a,b", "--restarts", "0", "--floor-empty", "--min-finite-fraction", "0.3"
        )
        self.assertEqual(status, 0, err)
        self.assertEqual(
            self.saved_record(out)[1]["training"]["options"],
            {"min_finite_fraction": 0.3, "floor_empty": True},
        )

    def test_a_floored_emulator_is_accepted_and_reads_as_stale_without_the_option(self):
        """emulator_training re-reads with the recorded option (identity equal); the same sets
        read without it give another identity."""
        from mimic_bench.region import emulator_training
        from mimic_bench.training import training_data

        self.write_floor_runs()
        status, out, err = self.main("--train", "a,b", "--restarts", "0", "--floor-empty")
        self.assertEqual(status, 0, err)
        identity, record = self.saved_record(out)
        emulator = load_emulator(self.store, identity)
        self.assertEqual(
            emulator_training(self.spec, self.store, emulator).identity,
            record["training"]["identity"],
        )
        self.assertNotEqual(
            training_data(self.spec, self.store, ["a", "b"]).identity,
            record["training"]["identity"],
        )

    def test_the_count_read_out_on_four_rows(self):
        """mf [9, 9.1) holds 0, 3, 5 and 8 objects: finite fraction 0.75 (3 of 4 rows), minimum 0,
        median 4; dens snap002 has no counts; mf [9.2, 9.3), finite in every row, holds 1 object in
        each, below FEW_OBJECTS, so it is listed too. Known-bad: with the threshold at 1, its
        minimum of 1 is not below it and it is not listed."""
        self.write_four_runs()
        status, out, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 0, err)
        self.assertIn(
            "\n  mf [9, 9.1): finite fraction 0.75 (3 of 4 rows); count minimum 0, median 4\n", out
        )
        self.assertIn(
            "\n  dens snap002: finite fraction 0.5 (2 of 4 rows); no count recorded\n", out
        )
        rare = "\n  mf [9.2, 9.3): finite fraction 1 (4 of 4 rows); count minimum 1, median 1\n"
        self.assertIn(rare, out)
        with mock.patch.object(multi_emulator, "FEW_OBJECTS", 1):
            status, out, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 0, err)
        self.assertNotIn(rare, out)
        self.assertIn("\n  mf [9, 9.1): finite fraction 0.75", out)

    def test_known_bad_floor_empty_with_emulator_is_the_form_error(self):
        status, _, err = self.main("--emulator", "0" * 64, "--floor-empty")
        self.assertEqual(status, 1, err)
        self.assertIn("--floor-empty", err)
        self.assertIn("--train", err)

    def test_known_bad_an_out_of_range_seed_exits_1(self):
        status, _, err = self.main("--train", "a", "--seed", str(2**32))
        self.assertEqual(status, 1)
        self.assertIn("seed", err)
        self.assertIn(str(2**32), err)
        self.assertFalse((self.store / EMULATORS).exists())

    def lock_during_fit(self, release_after_s: float | None):
        """Patch fit_emulator to fit, then take the store lock as another command would, and
        release it ``release_after_s`` seconds later (never when None)."""
        real = multi_emulator.fit_emulator
        lock = self.store / LOCK_NAME

        def fit_then_lock(*args, **kwargs):
            emulator = real(*args, **kwargs)
            lock.write_text("host: elsewhere\npid: 4242\nstarted_utc: 2026-11-24T00:00:00+00:00\n")
            if release_after_s is not None:
                timer = threading.Timer(release_after_s, lock.unlink)
                timer.start()
                self.addCleanup(timer.cancel)
            return emulator

        return mock.patch.object(multi_emulator, "fit_emulator", fit_then_lock)

    def test_a_lock_taken_during_the_fit_is_waited_for(self):
        """run takes the lock between the read and the save and frees it 0.3 s later: emulate
        reports that it waits (naming the holder), then saves."""
        with self.lock_during_fit(0.3), mock.patch.object(multi_emulator, "LOCK_POLL_S", 0.05):
            with mock.patch.object(multi_emulator, "LOCK_REPORT_S", 0.0):
                status, out, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 0, err)
        self.assertIn("waiting for the store lock", out)
        self.assertIn("host: elsewhere, pid: 4242", out)
        identity = out.split("emulator ")[1].split()[0]
        self.assertEqual(load_emulator(self.store, identity).identity, identity)
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_an_interrupt_while_waiting_ends_without_saving(self):
        """SIGINT or SIGTERM during the wait: exit 2, a message that the fit was not saved,
        nothing saved, the other command's lock left alone, the handlers restored."""
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=signum.name):
                before = signal.getsignal(signum)

                def interrupting_sleep(seconds, signum=signum):
                    os.kill(os.getpid(), signum)

                with self.lock_during_fit(None):
                    with mock.patch.object(multi_emulator, "_sleep", interrupting_sleep):
                        status, out, err = self.main("--train", "a", "--restarts", "0")
                self.assertEqual(status, 2, err)
                self.assertIn(signum.name, err)
                self.assertIn("waiting for the store lock", out)
                self.assertFalse((self.store / EMULATORS).exists())
                self.assertTrue((self.store / LOCK_NAME).exists())
                self.assertEqual(signal.getsignal(signum), before)
                (self.store / LOCK_NAME).unlink()

    def test_an_interrupt_during_the_save_lets_it_finish_then_exits_2(self):
        """SIGTERM sent while the lock is held and the save runs: the save finishes (the emulator
        is stored and loads), then the command reports the signal and exits 2, saying so."""
        real = multi_emulator.save_emulator

        def signalling_save(*args, **kwargs):
            os.kill(os.getpid(), signal.SIGTERM)
            return real(*args, **kwargs)

        before = signal.getsignal(signal.SIGTERM)
        with mock.patch.object(multi_emulator, "save_emulator", signalling_save):
            status, out, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 2, err)
        identity = out.split("emulator ")[1].split()[0]
        self.assertIn("SIGTERM", err)
        self.assertIn(identity, err)
        self.assertEqual(load_emulator(self.store, identity).identity, identity)
        self.assertFalse((self.store / LOCK_NAME).exists())
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_known_bad_a_locked_store_exits_1(self):
        (self.store / LOCK_NAME).write_text("host: elsewhere\n")
        status, _, err = self.main("--train", "a")
        self.assertEqual(status, 1)
        self.assertIn(str(self.store / LOCK_NAME), err)

    def test_usage_mistakes_exit_2(self):
        for arguments in (("--train", "a", "--workers", "0"), ("--train", "a", "--restarts", "-1")):
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    self.main(*arguments)
                self.assertEqual(caught.exception.code, 2)

    def test_the_id_follows_a_training_value_and_a_transform(self):
        """Refitting after a stored value changes, or after the transform file changes, gives a
        new emulator id (through the training identity)."""
        from mimic_bench.training import training_data

        settings = FitSettings(restarts=0)

        def identity(spec):
            data = training_data(spec, self.store, ["a"])
            return save_emulator(fit_emulator(data, settings), self.store)

        first = identity(self.spec)
        self.assertEqual(identity(self.spec), first)
        changed = stored_k0()
        changed["multi"]["phi"][0] = 1.5e-4
        self.write_runs(k0=changed)
        second = identity(self.spec)
        self.assertNotEqual(second, first)
        path = self.root / COLUMNS_FILE
        path.write_text(path.read_text() + "\n# an edit\n")
        self.assertNotEqual(identity(self.load(analytic_spec_raw())), second)


if __name__ == "__main__":
    unittest.main()
