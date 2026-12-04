"""The pure reducers: a known-good and a known-bad control for each, values worked out by hand.

Every expected value is computed here from the arithmetic in its comment, never by the function
under test. The known-bad controls are the faults the reducers must show: a mass function divided
by the whole box or by an h-unit volume, a density of the wrong snapshot, masses binned with
unconverted edges, a median bin below its minimum count (its median and its 16th and 84th
percentiles NaN), and refused negative or non-finite values.
"""

import math
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import assert_approx  # noqa: E402
from mimic_bench.calibration_spec import _observations  # noqa: E402
from mimic_bench.reducers import (  # noqa: E402
    ReductionError,
    binned_median,
    density,
    log10_or_nan,
    mass_function,
    physical_volume,
    sums,
)

H = 0.73
"""The h of the controls."""

H_CUBED = 0.389017
"""0.73^3 by hand: 0.73 x 0.73 = 0.5329; 0.5329 x 0.73 = 0.389017."""


class TestLog10OrNan(unittest.TestCase):
    """log10 for positive values, NaN for zero, refusal otherwise."""

    def test_known_good(self):
        """log10(1) = 0, log10(10) = 1, zero -> NaN, log10(1000) = 3."""
        result = log10_or_nan(np.array([1.0, 10.0, 0.0, 1000.0]))
        np.testing.assert_array_equal(np.isnan(result), [False, False, True, False])
        assert_approx(result[[0, 1, 3]], [0.0, 1.0, 3.0])

    def test_known_bad_negative_and_non_finite_are_refused(self):
        """A negative, NaN or infinite value is refused, never turned into NaN."""
        for bad in (-1.0, math.nan, math.inf):
            with self.subTest(bad=bad), self.assertRaises(ReductionError):
                log10_or_nan(np.array([1.0, bad]))


class TestMassFunction(unittest.TestCase):
    """Counts per bin, phi per comoving h-free Mpc^3 per dex, zeros counted apart."""

    def test_known_good_half_open_bins_last_closed_and_zeros_counted(self):
        """Edges 8, 9, 10: 5e8 and 1e8 in bin 0; 1e9 (lower edge) and 1e10 (last edge) in bin 1."""
        masses = np.array([1e8, 5e8, 1e9, 1e10, 1e11, 0.0, 0.0, 1e7])
        counts, phi, n_zero = mass_function(masses, [8.0, 9.0, 10.0], 100.0)
        # 1e11 is above the last edge and 1e7 below the first, so in no bin; two zeros.
        self.assertEqual(counts.tolist(), [2, 2])
        self.assertEqual(n_zero, 2)
        # phi = count / (volume x width) = 2 / (100 x 1.0) = 0.02 in each bin.
        assert_approx(phi, [0.02, 0.02])

    def test_known_good_bin_width_enters_phi(self):
        """Edges 9.0, 9.1, 9.2: 10^9.05 twice in bin 0 and 10^9.15 once: phi = n / (V x 0.1)."""
        masses = np.array([10**9.05, 10**9.05, 10**9.15])
        counts, phi, _ = mass_function(masses, [9.0, 9.1, 9.2], 1000.0)
        self.assertEqual(counts.tolist(), [2, 1])
        # 2 / (1000 x 0.1) = 0.02; 1 / (1000 x 0.1) = 0.01.
        assert_approx(phi, [0.02, 0.01])

    def test_known_bad_whole_box_differs_by_log10_64(self):
        """Dividing by the whole box instead of 8 of its 512 files is 1.806 dex too low."""
        masses = np.array([10**9.05] * 7)
        edges = [9.0, 9.1]
        box = 500.0**3 / H_CUBED  # the whole box, comoving h-free Mpc^3
        sub = box * 8 / 512  # files 0-7 of 512
        _, phi_sub, _ = mass_function(masses, edges, sub)
        _, phi_box, _ = mass_function(masses, edges, box)
        # log10(512 / 8) = log10(64) = 6 log10(2) = 1.806179973983887.
        assert_approx(np.log10(phi_sub) - np.log10(phi_box), 1.806179973983887, abs_tol=1e-12)

    def test_known_bad_volume_without_h_cubed_differs_by_3_log10_h(self):
        """Dividing by the (Mpc/h)^3 volume, forgetting h^3, shifts phi by 3 log10(h) dex."""
        masses = np.array([10**9.05] * 3)
        volume_h = 62.5**3 * 4 / 8  # (Mpc/h)^3
        volume_phys = physical_volume(volume_h, H)
        # By hand: 62.5^3 = 244140.625; half of it 122070.3125; over 0.389017.
        assert_approx(volume_phys, 122070.3125 / H_CUBED)
        _, phi_good, _ = mass_function(masses, [9.0, 9.1], volume_phys)
        _, phi_slip, _ = mass_function(masses, [9.0, 9.1], volume_h)
        # log10(phi_good / phi_slip) = log10(V_h / V_phys) = log10(h^3) = 3 x (-0.1366771398).
        assert_approx(np.log10(phi_good / phi_slip), 3 * -0.1366771398795441, abs_tol=1e-12)

    def test_known_bad_unconverted_edges_give_different_counts(self):
        """10^9.105 Msun is in bin 0 of the converted edges and bin 1 of the table's own."""
        # Table edges 9.0, 9.1, 9.2 in log10(M / (Msun h^-2)), Salpeter; converted to h-free Msun
        # and the model's IMF: + (-2) log10(0.73) - 0.26 = 0.27335428 - 0.26 = +0.01335428.
        table = [9.0, 9.1, 9.2]
        converted = [9.01335428, 9.11335428, 9.21335428]
        masses = np.array([10**9.05, 10**9.105, 10**9.15])
        good, _, _ = mass_function(masses, converted, 1.0)
        slip, _, _ = mass_function(masses, table, 1.0)
        self.assertEqual(good.tolist(), [2, 1])
        self.assertEqual(slip.tolist(), [1, 2])

    def test_known_bad_negative_or_non_finite_mass_is_refused(self):
        """A negative, NaN or infinite mass is refused, never counted or dropped."""
        for bad in (-1e9, math.nan, math.inf):
            with self.subTest(bad=bad), self.assertRaises(ReductionError):
                mass_function(np.array([1e9, bad]), [8.0, 10.0], 1.0)

    def test_known_bad_edges_and_volume_are_refused(self):
        """Edges not strictly increasing, and a zero volume, are refused."""
        with self.assertRaises(ReductionError):
            mass_function(np.array([1e9]), [9.0, 9.0, 9.2], 1.0)
        with self.assertRaises(ReductionError):
            mass_function(np.array([1e9]), [9.0, 9.2], 0.0)


class TestBinnedMedian(unittest.TestCase):
    """The median per bin through the observations reader, with its drops counted."""

    # log x, log y per galaxy; NaN marks a zero (as log10_or_nan gives it).
    X = np.array([9.2, 9.5, 9.7, 9.4, math.nan, math.nan, 10.5, 12.0])
    Y = np.array([6.0, 6.5, 7.0, math.nan, 7.0, math.nan, 7.5, 8.0])

    def test_known_good_median_counts_and_drops(self):
        """Bin [9, 10): y 6.0, 6.5, 7.0 -> median 6.5; bin [10, 11]: one galaxy, below 2 -> NaN."""
        result = binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 2)
        self.assertEqual(result.count.tolist(), [3, 1])
        assert_approx(result.median[0], 6.5)
        # The galaxy with x 9.4 and y zero is dropped in bin 0; the two with x zero are dropped
        # with no bin; x 12.0 is outside the edges and in no bin at all.
        self.assertEqual(result.dropped.tolist(), [1, 0])
        self.assertEqual(result.dropped_no_x, 2)

    def test_known_bad_a_bin_below_min_count_is_nan(self):
        """Bin [10, 11] holds one galaxy, fewer than min_count 2, so its median is NaN."""
        result = binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 2)
        self.assertTrue(math.isnan(result.median[1]))
        # With min_count 1 the same bin has its one value as its median: 7.5.
        assert_approx(binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 1).median[1], 7.5)

    def test_known_good_percentiles_on_the_median_set(self):
        """Bin [9, 10) holds y 6.0, 6.5, 7.0 (the galaxy with x 9.4 and y zero is not in it).

        numpy's linear percentile of n = 3 sorted values sits at position (n - 1) p / 100: the
        16th at 0.32, 6.0 + 0.32 x (6.5 - 6.0) = 6.16; the 84th at 1.68, 6.5 + 0.68 x 0.5 = 6.84.
        The median's set is exactly this: a percentile that also took the dropped galaxy, or x
        12.0's galaxy outside the edges (y 8.0), would differ."""
        result = binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 2)
        assert_approx(result.p16[0], 6.16)
        assert_approx(result.p84[0], 6.84)
        # With min_count 1 the one-galaxy bin [10, 11] has both percentiles at its value, 7.5:
        # x 12.0 (y 8.0) is outside the closed last bin, so it does not enter.
        one = binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 1)
        assert_approx([one.p16[1], one.p84[1]], [7.5, 7.5])

    def test_known_bad_a_bin_below_min_count_has_nan_percentiles(self):
        """Bin [10, 11] holds one galaxy, fewer than min_count 2: p16 and p84 are NaN, as the
        median is, never the one value."""
        result = binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 2)
        self.assertTrue(math.isnan(result.p16[1]))
        self.assertTrue(math.isnan(result.p84[1]))
        self.assertTrue(math.isnan(result.median[1]))

    def test_known_bad_a_percentile_set_differing_from_the_median_count_is_refused(self):
        """If the reader's count and the percentile set ever disagree, the reduction is refused
        (simulated by a reader whose counts are off by one), never stored silently."""
        reader = _observations()

        class Shifted:
            def binned_median(self, *arguments):
                centres, median, sigma, count = reader.binned_median(*arguments)
                return centres, median, sigma, count + 1

        with mock.patch("mimic_bench.reducers._observations", lambda: Shifted()):
            with self.assertRaises(ReductionError) as caught:
                binned_median(self.X, self.Y, [9.0, 10.0, 11.0], 2)
        self.assertIn("internal fault", str(caught.exception))

    def test_known_bad_a_zero_not_passed_through_log10_or_nan_is_refused(self):
        """log10(0) = -inf reaching the median is refused, never binned or dropped silently."""
        with np.errstate(divide="ignore"):
            x = np.log10(np.array([1e9, 0.0]))
        with self.assertRaises(ReductionError):
            binned_median(x, np.array([6.0, 6.0]), [8.0, 10.0], 1)

    def test_known_bad_a_negative_value_is_refused_before_the_median(self):
        """The selection's refusal: a negative linear value never reaches the median."""
        with self.assertRaises(ReductionError):
            log10_or_nan(np.array([1e9, -1e9]))

    def test_known_bad_mismatched_lengths_and_min_count_are_refused(self):
        """x and y of different lengths, and a min_count below 1, are refused."""
        with self.assertRaises(ReductionError):
            binned_median(np.array([9.5]), np.array([6.0, 7.0]), [9.0, 10.0], 1)
        with self.assertRaises(ReductionError):
            binned_median(np.array([9.5]), np.array([6.0]), [9.0, 10.0], 0)


class TestDensity(unittest.TestCase):
    """The sum of every galaxy's value, zeros included, over the volume."""

    def test_known_good_sum_over_volume(self):
        """(1 + 2 + 0 + 3) / 2 = 3."""
        self.assertEqual(density(np.array([1.0, 2.0, 0.0, 3.0]), 2.0), 3.0)

    def test_known_bad_wrong_snapshot_catalogue_differs(self):
        """The density of another snapshot's catalogue is not the known-good one."""
        right = np.array([1.0, 2.0, 0.0, 3.0])  # sum 6
        wrong = np.array([4.0, 0.0])  # sum 4
        volume = 2.0
        self.assertEqual(density(right, volume), 3.0)  # 6 / 2
        self.assertEqual(density(wrong, volume), 2.0)  # 4 / 2

    def test_known_bad_negative_or_non_finite_value_is_refused(self):
        """A negative, NaN or infinite value is refused."""
        for bad in (-1.0, math.nan, math.inf):
            with self.subTest(bad=bad), self.assertRaises(ReductionError):
                density(np.array([1.0, bad]), 1.0)


class TestSums(unittest.TestCase):
    """The raw sum of every galaxy's value and the sum of the squares, free of the volume."""

    def test_known_good_sum_and_sum_of_squares(self):
        """1 + 2 + 0 + 3 = 6 and 1 + 4 + 0 + 9 = 14; no galaxies give 0 and 0."""
        self.assertEqual(sums(np.array([1.0, 2.0, 0.0, 3.0])), (6.0, 14.0))
        self.assertEqual(sums(np.array([])), (0.0, 0.0))

    def test_known_bad_square_of_sum_differs(self):
        """The square of the sum (36) is not the sum of the squares (14), and the volume does not
        enter: the density over a volume of 2 is 3, the raw sum still 6."""
        total, total_sq = sums(np.array([1.0, 2.0, 0.0, 3.0]))
        self.assertNotEqual(total_sq, total**2)
        self.assertNotEqual(total, density(np.array([1.0, 2.0, 0.0, 3.0]), 2.0))

    def test_known_bad_negative_or_non_finite_value_is_refused(self):
        """A negative, NaN or infinite value is refused, as by the density."""
        for bad in (-1.0, math.nan, math.inf):
            with self.subTest(bad=bad), self.assertRaises(ReductionError):
                sums(np.array([1.0, bad]))


if __name__ == "__main__":
    unittest.main()
