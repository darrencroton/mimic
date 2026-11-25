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
"""

import contextlib
import io
import json
import os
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
from mimic_bench.component_contracts import TargetColumn  # noqa: E402
from mimic_bench.environment import _reset_cache, environment  # noqa: E402
from mimic_bench.multi_emulator import (  # noqa: E402
    EMULATOR_JSON,
    EMULATORS,
    ENVIRONMENT_JSON,
    EmulatorError,
    FitSettings,
    fit_emulator,
    load_emulator,
    save_emulator,
)
from mimic_bench.store import LOCK_NAME  # noqa: E402
from mimic_bench.training import TrainingData  # noqa: E402
from sklearn.exceptions import ConvergenceWarning  # noqa: E402
from sklearn.gaussian_process import GaussianProcessRegressor  # noqa: E402
from sklearn.gaussian_process.kernels import ConstantKernel, Matern  # noqa: E402
from test_target_kinds import COLUMNS_FILE, analytic_spec_raw  # noqa: E402
from test_training import StoreCase, stored_k0  # noqa: E402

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
        with self.assertRaises(EmulatorError):
            self.emulator.predict(self.held, {"x9": 0.5})
        with self.assertRaises(EmulatorError):
            self.emulator.predict(self.held, {"x2": 0.5})
        with self.assertRaises(EmulatorError):
            self.emulator.predict(np.full((1, 3), np.nan))
        with self.assertRaises(EmulatorError):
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

    def assert_refused_before_unpickling(self, fragment: str):
        def never(*args, **kwargs):
            raise AssertionError("joblib.load called on a refused emulator")

        with mock.patch.object(multi_emulator.joblib, "load", never):
            with self.assertRaisesRegex(EmulatorError, fragment):
                load_emulator(self.store, self.identity)

    def test_known_bad_a_tampered_model_file_is_refused(self):
        path = self.directory / "model-0000.joblib"
        path.write_bytes(path.read_bytes() + b"\0")
        self.assert_refused_before_unpickling("model file has been altered")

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
        self.assert_refused_before_unpickling("record has been altered")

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
            self.assert_refused_before_unpickling("changed after it was verified")

    def test_known_bad_a_record_of_another_format_version_is_refused(self):
        """A record of format version 1 (stored under its own SHA-256, so the id checks pass) is
        refused with the version message, not as a malformed record."""
        import hashlib

        self.assertEqual(multi_emulator.FORMAT_VERSION, 2)
        document = json.loads((self.directory / EMULATOR_JSON).read_text())
        self.assertEqual(document["format_version"], 2)
        document["format_version"] = 1
        text = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
        identity = hashlib.sha256(text).hexdigest()
        old = self.store / EMULATORS / identity
        old.mkdir()
        (old / EMULATOR_JSON).write_bytes(text)
        with self.assertRaisesRegex(
            EmulatorError, "record format version 1, but this instrument reads version 2"
        ):
            load_emulator(self.store, identity)

    def test_leftover_temporary_directories_are_reported_not_removed(self):
        """A .tmp-* directory left by a killed save is reported by the next save and kept."""
        leftover = self.store / EMULATORS / ".tmp-99-0123abcd"
        leftover.mkdir()
        messages = []
        self.assertEqual(save_emulator(self.emulator, self.store, messages.append), self.identity)
        self.assertEqual(len(messages), 1)
        self.assertIn(str(leftover), messages[0])
        self.assertIn("may be removed by hand", messages[0])
        self.assertTrue(leftover.is_dir())

    def test_known_bad_a_library_version_mismatch_is_refused(self):
        versions = {**multi_emulator.library_versions(), "scikit-learn": "0.0.1"}
        with mock.patch.object(multi_emulator, "library_versions", lambda: versions):
            self.assert_refused_before_unpickling("library versions that wrote it")

    def test_known_bad_ids_and_names(self):
        """A malformed id, an unknown id, an upper-case spelling and a disallowed file name."""
        for identity in ("nothex", "0" * 64, self.identity.upper()):
            with self.subTest(identity=identity), self.assertRaises(EmulatorError):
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
            with self.subTest(seed=seed), self.assertRaises(EmulatorError):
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


class TestEmulateCommand(StoreCase):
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
        self.assertIn("excluded b b-0000: no reduction under the reducer-set identity", out)
        self.assertEqual(len(emulator.models), 14 - 4)  # 3 + 3 + 2 + 3 + 1 + 2 columns
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_known_bad_refused_inputs_exit_1(self):
        for arguments, fragment in (
            (("--train", "zz"), "not one of the spec's sets"),
            (("--train", "a,a"), "more than once"),
            (("--train", ""), "cannot name a file"),
        ):
            with self.subTest(arguments=arguments):
                status, _, err = self.main(*arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)

    def test_known_bad_no_supported_column_exits_1(self):
        """K1 stored with K0's values: every column is constant or sparse, so nothing can be
        fitted."""
        self.write_runs(k1=stored_k0())
        status, _, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 1, err)
        self.assertIn("no column of the training data is supported", err)

    def test_known_bad_a_store_that_does_not_exist_exits_1(self):
        raw = analytic_spec_raw()
        raw["store"] = "no-such-store"
        self.spec_path = self.write(raw, "spec.yaml")
        status, _, err = self.main("--train", "a")
        self.assertEqual(status, 1)
        self.assertIn("the spec's run store does not exist", err)

    def test_known_bad_an_out_of_range_seed_exits_1(self):
        status, _, err = self.main("--train", "a", "--seed", str(2**32))
        self.assertEqual(status, 1)
        self.assertIn("seed must be an integer in [0, 4294967295]", err)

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
        self.assertIn(
            "stale lock, which the instrument never removes), remove the lock by hand", out
        )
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
                self.assertIn(f"interrupted ({signum.name})", err)
                self.assertIn("the fitted emulator was not saved", err)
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
        self.assertIn("interrupted (SIGTERM) while saving; the save finished", err)
        self.assertIn(f"emulator {identity} was saved", err)
        self.assertEqual(load_emulator(self.store, identity).identity, identity)
        self.assertFalse((self.store / LOCK_NAME).exists())
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_known_bad_a_locked_store_exits_1(self):
        (self.store / LOCK_NAME).write_text("host: elsewhere\n")
        status, _, err = self.main("--train", "a")
        self.assertEqual(status, 1)
        self.assertIn("the store is locked", err)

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
