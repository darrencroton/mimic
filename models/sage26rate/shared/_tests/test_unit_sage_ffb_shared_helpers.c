/**
 * @file    test_unit_sage_ffb_shared_helpers.c
 * @brief   Unit tests of the shared helpers: the FFB feedback budget
 *          (shared/sage_ffb_feedback_physics.h), the H I block (shared/sage_hi_physics.h) and the
 *          disk yield (shared/sage_metal_yield_physics.h)
 *
 * Every expectation is derived independently of the helper under test: a literal from inputs
 * chosen so the result is exact, or SAGE26's expression written here in its operand order; never
 * by calling the helper under test. libm's pow, exp and log are called by the helper and by the
 * expectation alike.
 *
 * FFB feedback budget (SAGE26's compute_sn_feedback_ffb):
 * - test_ffb_feedback_valid_capped: a valid scaling (Vvir 100 km/s, z 1) above 60 km/s: the
 *   division form of the velocity term, the eta cap binding, MassLoading written as the float
 *   eta, reheated = eta * stars, the stars below the cold gas (no cap), E_FB below E_lift: no
 *   ejection
 * - test_ffb_feedback_valid_ejects: the same with the eta cap not binding: E_FB above E_lift ejects
 * - test_ffb_feedback_low_velocity_floor: Vvir 0.5 km/s: the velocity floored at 1 for the scaling
 *   (pow(1/60, -3.2)), the unfloored Vvir in the eta cap and the ejection, the coupling capped
 * - test_ffb_feedback_invalid_vvir: Vvir 0 and -5: MassLoading written as +0.0f over its seeded
 *   value, reheated 0, no ejection, stars unchanged
 * - test_ffb_feedback_invalid_redshift: z -0.5 with Vvir 100: the same, although Vvir > 0
 * - test_ffb_feedback_stars_capped: stars above the cold gas the caller passes: the reheated mass
 *   is eta times the stars as passed, then the stars alone are capped at the cold gas, and the
 *   ejection is formed from the capped stars and that reheated mass; a balance of stars plus
 *   reheated mass against the cold gas would give other values
 * - test_ffb_feedback_no_balance: stars below the cold gas but stars + reheated above it: neither
 *   the stars nor the reheated mass is reduced
 * H I block (SAGE26's calculate_h1gas and ionized_gas_fraction):
 * - test_hi_paths: a table of cold gas, H2 and radius rows, each H1gas equal to SAGE26's
 *   expression written here and nothing but H1gas written: the ionisation cut's general
 *   expression (0 < f_ion < 1), a disk below the cut (f_ion 1), a non-positive radius (f_ion 0),
 *   H2 above the cold hydrogen (atomicH floored at +0), and the FFB path's H2gas +0, where the
 *   block is the plain multiply ColdGas * 0.74
 * Disk yield:
 * - test_yield_above_floor_routing: the retained metals to the cold gas, the escaping metals to the
 *   central's selected metals by the CENTRAL's Regime, with retained and escaping
 *   amounts that differ (FracZleaveDisk 0.25), the central's float Mvir in the scale, the stars the
 *   argument (NewStellarMass not read or written)
 * - test_yield_below_floor: ColdGas at or below 1e-8: all of Yield * stars to the central's
 * selected metals, the cold metals untouched
 * - test_yield_carriers: each reservoir takes new metals only as far as its metal-free gas can
 *   carry them, the central's ejected gas takes the rest under the same limit, and what finds no
 *   carrier is not made
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/types.h"
#include "shared/sage_ffb_feedback_physics.h"
#include "shared/sage_hi_physics.h"
#include "shared/sage_metal_yield_physics.h"
#include "util/error.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/* Literal code constants for the budget tests: EtaSNcode 2 with EnergySNcode 1000 (the eta cap
 * binds at 100 km/s) or 1e5 (it does not) */
#define TEST_ETA_SN_CODE 2.0
#define TEST_ENERGY_SN_CODE_LOW 1000.0
#define TEST_ENERGY_SN_CODE_HIGH 1.0e5
#define TEST_EPSILON 2.9
#define TEST_EJECTION_EFFICIENCY 0.3
#define SEEDED_MASS_LOADING 123.25f

static int same_f64(const double a, const double b) { return memcmp(&a, &b, sizeof(a)) == 0; }
static int same_f32(const float a, const float b) { return memcmp(&a, &b, sizeof(a)) == 0; }

// ============================================================================
// FFB FEEDBACK BUDGET
// ============================================================================

/** SAGE26's compute_sn_feedback_ffb, written out; `balance` instead scales
 *  stars and reheated mass together when their sum exceeds the cold gas (the main path's
 *  balance), to show that an input discriminates */
struct ffb_expected {
  double stars, reheated, ejected;
  float mass_loading;
};

static struct ffb_expected expected_ffb_with(const float vvir, const double z,
                                             const double cold_gas, const double stars_in,
                                             const float mass_loading_in, const double energy_sn,
                                             const int balance) {
  struct ffb_expected e = {stars_in, 0.0, 0.0, mass_loading_in};
  double fire_scaling = 0.0;
  int valid = 0;
  const double vc = vvir;
  if (vc > 0.0 && z >= 0.0) {
    const double vc_floored = (vc < 1.0) ? 1.0 : vc;
    const double z_term = pow(1.0 + z, 1.25);
    /* SAGE parity: pow(x, -1.0) is written as 1.0 / x, as SAGE26 computes it */
    const double v_term =
        (vc_floored < 60.0) ? pow(vc_floored / 60.0, -3.2) : 1.0 / (vc_floored / 60.0);
    fire_scaling = z_term * v_term;
    valid = 1;
  }
  if (valid) {
    const double eta_raw = TEST_EPSILON * fire_scaling;
    double eta = eta_raw;
    if (vvir > 0.0) {
      const double esn = TEST_ETA_SN_CODE * energy_sn;
      const double eta_max = 2.0 * esn / ((double)vvir * (double)vvir);
      eta = (eta_raw > eta_max) ? eta_max : eta_raw;
    }
    e.mass_loading = (float)eta;
    e.reheated = eta * e.stars;
  } else {
    e.mass_loading = 0.0f;
  }
  if (balance) {
    if ((e.stars + e.reheated) > cold_gas && (e.stars + e.reheated) > 0.0) {
      const double fac = cold_gas / (e.stars + e.reheated);
      e.stars *= fac;
      e.reheated *= fac;
    }
  } else if (e.stars > cold_gas) {
    e.stars = cold_gas;
  }
  if (vvir > 0.0 && valid) {
    double coupling = TEST_EJECTION_EFFICIENCY * fire_scaling;
    if (coupling > 2.0) {
      coupling = 2.0;
    }
    const double E_FB = coupling * 0.5 * e.stars * (TEST_ETA_SN_CODE * energy_sn);
    const double E_lift = 0.5 * e.reheated * vc * vc;
    e.ejected = (E_FB > E_lift) ? (E_FB - E_lift) / (0.5 * vc * vc) : 0.0;
  }
  if (e.ejected < 0.0) {
    e.ejected = 0.0;
  }
  return e;
}

static struct ffb_expected expected_ffb(const float vvir, const double z, const double cold_gas,
                                        const double stars_in, const float mass_loading_in,
                                        const double energy_sn) {
  return expected_ffb_with(vvir, z, cold_gas, stars_in, mass_loading_in, energy_sn, 0);
}

/** @brief Run the helper and compare every output bit for bit with the written-out budget */
static int run_and_compare(const float vvir, const double z, const double cold_gas,
                           const double stars_in, const double energy_sn,
                           struct MimicSageFfbFeedbackLocals *l, struct ffb_expected *got) {
  float mass_loading = SEEDED_MASS_LOADING;
  double stars = stars_in, reheated = -1.0, ejected = -1.0;
  mimic_sage_ffb_sn_feedback(vvir, z, cold_gas, TEST_EPSILON, TEST_EJECTION_EFFICIENCY,
                             TEST_ETA_SN_CODE, energy_sn, &stars, &reheated, &ejected,
                             &mass_loading, l);
  const struct ffb_expected e =
      expected_ffb(vvir, z, cold_gas, stars_in, SEEDED_MASS_LOADING, energy_sn);
  got->stars = stars;
  got->reheated = reheated;
  got->ejected = ejected;
  got->mass_loading = mass_loading;
  return same_f64(stars, e.stars) && same_f64(reheated, e.reheated) &&
         same_f64(ejected, e.ejected) && same_f32(mass_loading, e.mass_loading);
}

static int test_ffb_feedback_valid_capped(void) {
  struct MimicSageFfbFeedbackLocals l;
  struct ffb_expected got;
  TEST_ASSERT(run_and_compare(100.0f, 1.0, 1000.0f, 0.5, TEST_ENERGY_SN_CODE_LOW, &l, &got),
              "valid scaling at 100 km/s: every output equals SAGE26's expressions bit for bit");
  TEST_ASSERT(l.fire.scaling_valid == 1 && l.fire.high_velocity == 1,
              "the scaling is valid and takes the high-velocity term");
  /* eta_max = 2 * 2000 / 100^2 = 0.4, below 2.9 * scaling */
  TEST_ASSERT(l.fire.eta_cap_binds == 1 && same_f64(l.fire.eta, 0.4) && got.mass_loading == 0.4f,
              "the eta cap binds at 0.4 and MassLoading is its float");
  TEST_ASSERT(same_f64(got.reheated, 0.4 * 0.5), "reheated = eta * stars");
  TEST_ASSERT(l.stars_cap_binds == 0 && same_f64(got.stars, 0.5), "the stars are not capped");
  /* E_FB = 0.3 * scaling * 0.5 * 0.5 * 2000 is about 214, E_lift = 0.5 * 0.2 * 100^2 = 1000 */
  TEST_ASSERT(l.ejection_evaluated == 1 && l.fire.energy_ejects == 0 && same_f64(got.ejected, 0.0),
              "E_FB below E_lift ejects nothing");
  return TEST_PASS;
}

static int test_ffb_feedback_valid_ejects(void) {
  struct MimicSageFfbFeedbackLocals l;
  struct ffb_expected got;
  TEST_ASSERT(run_and_compare(100.0f, 1.0, 1000.0f, 0.5, TEST_ENERGY_SN_CODE_HIGH, &l, &got),
              "valid scaling, uncapped eta: every output equals SAGE26's expressions bit for bit");
  TEST_ASSERT(l.fire.eta_cap_binds == 0 && l.fire.coupling_capped == 0,
              "neither the eta cap (eta_max 40) nor the coupling cap binds");
  TEST_ASSERT(same_f32(got.mass_loading, (float)l.fire.eta) &&
                  got.mass_loading != SEEDED_MASS_LOADING,
              "MassLoading is the float of the uncapped eta");
  /* E_FB = 0.3 * scaling * 0.5 * 0.5 * 2e5 is about 21400, E_lift = 0.5 * 2.07 * 100^2 about 10300
   */
  TEST_ASSERT(l.fire.energy_ejects == 1 && got.ejected > 0.0, "E_FB above E_lift ejects");
  return TEST_PASS;
}

static int test_ffb_feedback_low_velocity_floor(void) {
  struct MimicSageFfbFeedbackLocals l;
  struct ffb_expected got;
  TEST_ASSERT(run_and_compare(0.5f, 2.0, 1000.0f, 0.25, TEST_ENERGY_SN_CODE_LOW, &l, &got),
              "valid scaling at 0.5 km/s: every output equals SAGE26's expressions bit for bit");
  TEST_ASSERT(l.fire.vc_floored == 1 && l.fire.high_velocity == 0,
              "the scaling's velocity is floored at 1 km/s and takes the -3.2 slope");
  TEST_ASSERT(l.fire.coupling_capped == 1 && same_f64(l.fire.coupling, 2.0),
              "the coupling is capped at 2");
  TEST_ASSERT(l.fire.eta_cap_vvir_nonpositive == 0 && same_f64(l.fire.eta_max, 2.0 * 2000.0 / 0.25),
              "the eta cap uses the unfloored Vvir 0.5");
  return TEST_PASS;
}

static int test_ffb_feedback_invalid_vvir(void) {
  const float velocities[2] = {0.0f, -5.0f};
  for (int k = 0; k < 2; k++) {
    char msg[160];
    struct MimicSageFfbFeedbackLocals l;
    struct ffb_expected got;
    snprintf(msg, sizeof(msg),
             "Vvir = %g: invalid scaling (Vvir <= 0): outputs equal SAGE26's expressions",
             (double)velocities[k]);
    TEST_ASSERT(
        run_and_compare(velocities[k], 1.0, 1000.0f, 0.5, TEST_ENERGY_SN_CODE_HIGH, &l, &got), msg);
    snprintf(msg, sizeof(msg), "Vvir = %g: an invalid scaling writes MassLoading +0.0f",
             (double)velocities[k]);
    TEST_ASSERT(same_f32(got.mass_loading, 0.0f), msg);
    snprintf(msg, sizeof(msg), "Vvir = %g: no reheating, no ejection, the stars unchanged",
             (double)velocities[k]);
    TEST_ASSERT(
        same_f64(got.reheated, 0.0) && same_f64(got.ejected, 0.0) && same_f64(got.stars, 0.5), msg);
    snprintf(msg, sizeof(msg), "Vvir = %g: no FIRE scaling", (double)velocities[k]);
    TEST_ASSERT(l.fire.scaling_valid == 0 && l.ejection_evaluated == 0, msg);
  }
  return TEST_PASS;
}

static int test_ffb_feedback_invalid_redshift(void) {
  struct MimicSageFfbFeedbackLocals l;
  struct ffb_expected got;
  TEST_ASSERT(run_and_compare(100.0f, -0.5, 1000.0f, 0.5, TEST_ENERGY_SN_CODE_HIGH, &l, &got),
              "invalid scaling (z < 0, Vvir > 0): outputs equal SAGE26's expressions");
  TEST_ASSERT(same_f32(got.mass_loading, 0.0f), "z < 0 writes MassLoading +0.0f although Vvir > 0");
  TEST_ASSERT(same_f64(got.reheated, 0.0) && same_f64(got.ejected, 0.0),
              "no reheating and no ejection with a positive Vvir");
  return TEST_PASS;
}

static int test_ffb_feedback_stars_capped(void) {
  struct MimicSageFfbFeedbackLocals l;
  struct ffb_expected got;
  /* stars 1 above ColdGas 0.7; eta = 2.9 * scaling (uncapped, eta_max 40) */
  TEST_ASSERT(run_and_compare(100.0f, 1.0, 0.7f, 1.0, TEST_ENERGY_SN_CODE_HIGH, &l, &got),
              "stars above the cold gas: outputs equal SAGE26's expressions bit for bit");
  TEST_ASSERT(l.stars_cap_binds == 1 && same_f64(got.stars, (double)0.7f) &&
                  same_f64(l.stars_in, 1.0),
              "the stars are capped at the cold gas");
  TEST_ASSERT(same_f64(got.reheated, l.fire.eta * 1.0),
              "the reheated mass is eta times the stars as passed, before the cap");
  /* E_FB = coupling * 0.5 * 0.7 * (2 * 1e5) and E_lift = 0.5 * reheated * 100^2, written out */
  const double e_fb = l.fire.coupling * 0.5 * (double)0.7f * (TEST_ETA_SN_CODE * 1.0e5);
  const double e_lift = 0.5 * got.reheated * 100.0 * 100.0;
  TEST_ASSERT(e_fb > e_lift && same_f64(got.ejected, (e_fb - e_lift) / (0.5 * 100.0 * 100.0)),
              "the ejection is formed from the capped stars and the uncapped reheated mass");
  /* The input discriminates: the balance of stars plus reheated mass gives other values */
  const struct ffb_expected balanced =
      expected_ffb_with(100.0f, 1.0, 0.7f, 1.0, SEEDED_MASS_LOADING, TEST_ENERGY_SN_CODE_HIGH, 1);
  TEST_ASSERT(!same_f64(balanced.stars, got.stars) && !same_f64(balanced.reheated, got.reheated) &&
                  !same_f64(balanced.ejected, got.ejected),
              "a balance against the cold gas would change the stars, reheated and ejected mass");
  return TEST_PASS;
}

static int test_ffb_feedback_no_balance(void) {
  struct MimicSageFfbFeedbackLocals l;
  struct ffb_expected got;
  /* stars 0.5 below ColdGas 0.7, reheated = eta * 0.5 above 0.2: stars + reheated > 0.7 */
  TEST_ASSERT(run_and_compare(100.0f, 1.0, 0.7f, 0.5, TEST_ENERGY_SN_CODE_HIGH, &l, &got),
              "stars + reheated above the cold gas: outputs equal SAGE26's expressions");
  TEST_ASSERT(got.stars + got.reheated > (double)0.7f, "stars + reheated exceed the cold gas");
  TEST_ASSERT(l.stars_cap_binds == 0 && same_f64(got.stars, 0.5) &&
                  same_f64(got.reheated, l.fire.eta * 0.5),
              "neither the stars nor the reheated mass is reduced");
  return TEST_PASS;
}

// ============================================================================
// H I BLOCK
// ============================================================================

/** SAGE26's ionized_gas_fraction, written out */
static double expected_f_ion(const double cold, const double rs, const double h) {
  if (cold <= 0.0 || rs <= 0.0 || h <= 0.0) {
    return 0.0;
  }
  const double mgas = cold * 1.0e10 / h;
  const double rs_pc = rs * 1.0e6 / h;
  const double sigma0 = mgas / (2.0 * M_PI * rs_pc * rs_pc);
  if (sigma0 <= 0.5) {
    return 1.0;
  }
  const double x = log(sigma0 / 0.5);
  double f = (1.0 + x) * 0.5 / sigma0;
  if (f < 0.0) {
    f = 0.0;
  }
  if (f > 1.0) {
    f = 1.0;
  }
  return f;
}

static struct GalaxyData hi_galaxy(const double cold, const float h2, const float rs) {
  struct GalaxyData g;
  memset(&g, 0, sizeof(g));
  g.ColdGas = cold;
  g.H2gas = h2;
  g.DiskScaleRadius = rs;
  g.H1gas = -7.0f;
  g.StellarMass = 3.0f;
  return g;
}

/** What a row's expected ionised fraction must be (the expectation is checked, not only used) */
enum f_ion_class { F_ION_ANY, F_ION_ZERO, F_ION_PARTIAL, F_ION_ONE };

static int test_hi_paths(void) {
  static const struct {
    const char *name;
    double cold;
    float h2, rs;
    enum f_ion_class f_ion_class;
  } rows[] = {
      /* ColdGas 1 (so ColdGas * 0.74 is exact), H2 0.25, r_s 0.004 Mpc/h */
      {"the general expression", 1.0, 0.25f, 0.004f, F_ION_PARTIAL},
      /* A disk entirely below the cut: tiny gas, large radius */
      {"sigma0 <= 0.5: fully ionised, H1gas 0", 1.0e-6, 0.0f, 1.0f, F_ION_ONE},
      /* A non-positive radius: f_ion 0, H1 = atomicH = 0.5 * 0.74 - 0.125 */
      {"r_s 0: f_ion 0, H1gas the atomic H", 0.5, 0.125f, 0.0f, F_ION_ZERO},
      /* H2 above the cold hydrogen: atomicH floored at 0 */
      {"atomicH < 0 floored at +0", 1.0, 0.875f, 0.004f, F_ION_ANY},
      /* On the FFB path H2gas is +0 and the block's fma is the plain multiply */
      {"H2gas +0, ColdGas 0.3", 0.3, 0.0f, 0.004f, F_ION_ANY},
      {"H2gas +0, ColdGas 1.7", 1.7, 0.0f, 0.004f, F_ION_ANY},
      {"H2gas +0, ColdGas 12.345", 12.345, 0.0f, 0.004f, F_ION_ANY},
      {"H2gas +0, ColdGas 3e-7", 3.0e-7, 0.0f, 0.004f, F_ION_ANY},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData g = hi_galaxy(rows[i].cold, rows[i].h2, rows[i].rs);
    struct GalaxyData before = g;
    mimic_sage_calculate_h1gas(&g, 0.73);

    double atomicH = rows[i].cold * 0.74 - (double)rows[i].h2;
    if (atomicH < 0.0) {
      atomicH = 0.0;
    }
    const double f_ion = expected_f_ion(rows[i].cold, (double)rows[i].rs, 0.73);
    TEST_ASSERT(rows[i].f_ion_class != F_ION_ZERO || f_ion == 0.0, rows[i].name);
    TEST_ASSERT(rows[i].f_ion_class != F_ION_ONE || f_ion == 1.0, rows[i].name);
    TEST_ASSERT(rows[i].f_ion_class != F_ION_PARTIAL || (f_ion > 0.0 && f_ion < 1.0), rows[i].name);
    TEST_ASSERT(same_f32(g.H1gas, (float)(atomicH * (1.0 - f_ion))), rows[i].name);
    TEST_ASSERT(!signbit(g.H1gas), "an empty H I reservoir is +0, never -0");

    before.H1gas = g.H1gas;
    TEST_ASSERT(memcmp(&before, &g, sizeof(g)) == 0, "only H1gas is written");
  }
  return TEST_PASS;
}

// ============================================================================
// DISK YIELD
// ============================================================================

static struct GalaxyData yield_galaxy(const double cold, const int regime) {
  struct GalaxyData g;
  memset(&g, 0, sizeof(g));
  g.ColdGas = cold;
  g.MetalsColdGas = 0.5f;
  g.MetalsHotGas = 0.25f;
  g.MetalsCGMgas = 0.125f;
  g.HotGas = 4.0f;
  g.CGMgas = 2.0f;
  g.Regime = regime;
  g.NewStellarMass = 99.0f;
  return g;
}

static int test_yield_above_floor_routing(void) {
  /* Yield 0.25, FracZleaveDisk 0.25, central Mvir 0 (exp(-0) = 1): FracZleaveDiskVal 0.25,
   * retained 0.25 * 0.75 * 1 = 0.1875, escaping 0.25 * 0.25 * 1 = 0.0625 */
  static const struct {
    int regime, to_cgm;
  } runs[2] = {{0, 1}, {1, 0}};
  for (int k = 0; k < 2; k++) {
    char msg[160];
    struct GalaxyData gal = yield_galaxy(1.0f, 1 - runs[k].regime);
    struct GalaxyData central = yield_galaxy(1.0f, runs[k].regime);
    struct MimicSageDiskYieldLocals l;
    mimic_sage_apply_disk_yield(&gal, &central, 0.0f, 1.0, 0.25, 0.25, &l);
    snprintf(msg, sizeof(msg), "central Regime %d: retained metals to the cold gas",
             runs[k].regime);
    TEST_ASSERT(gal.MetalsColdGas == 0.5f + 0.1875f, msg);
    snprintf(msg, sizeof(msg),
             "central Regime %d: the forming galaxy's own hot and CGM metals "
             "untouched",
             runs[k].regime);
    TEST_ASSERT(gal.MetalsHotGas == 0.25f && gal.MetalsCGMgas == 0.125f, msg);
    snprintf(msg, sizeof(msg), "central Regime %d: NewStellarMass neither read nor written",
             runs[k].regime);
    TEST_ASSERT(gal.NewStellarMass == 99.0f, msg);
    if (runs[k].to_cgm) {
      snprintf(msg, sizeof(msg),
               "central Regime %d: escaping "
               "metals to the central's CGM metals",
               runs[k].regime);
      TEST_ASSERT(central.MetalsCGMgas == 0.125f + 0.0625f && central.MetalsHotGas == 0.25f, msg);
    } else {
      snprintf(msg, sizeof(msg), "central Regime %d: escaping metals to the central's hot metals",
               runs[k].regime);
      TEST_ASSERT(central.MetalsHotGas == 0.25f + 0.0625f && central.MetalsCGMgas == 0.125f, msg);
    }
    snprintf(msg, sizeof(msg), "central Regime %d: the central's other fields untouched",
             runs[k].regime);
    TEST_ASSERT(central.MetalsColdGas == 0.5f && central.HotGas == 4.0f && central.CGMgas == 2.0f,
                msg);
    snprintf(msg, sizeof(msg),
             "central Regime %d: locals: above the floor, FracZleaveDiskVal 0.25, "
             "the selection",
             runs[k].regime);
    TEST_ASSERT(l.coldgas_above_threshold == 1 && same_f64(l.frac_z_leave_disk_val, 0.25) &&
                    l.reservoir_cgm == runs[k].to_cgm,
                msg);
  }
  /* A positive central Mvir: FracZleaveDiskVal = FracZleaveDisk * exp(-1.0 * Mvir / 30.0) with the
   * float Mvir */
  struct GalaxyData gal = yield_galaxy(1.0f, 0);
  struct GalaxyData central = yield_galaxy(1.0f, 1);
  struct MimicSageDiskYieldLocals l;
  const float mvir = 12.3f;
  mimic_sage_apply_disk_yield(&gal, &central, mvir, 1.0, 0.25, 0.25, &l);
  const double frac = 0.25 * exp(-1.0 * mvir / 30.0);
  const double escaping = 0.25 * frac * 1.0;
  TEST_ASSERT(same_f64(l.frac_z_leave_disk_val, frac), "the central's float Mvir in the scale");
  TEST_ASSERT(same_f64(central.MetalsHotGas, 0.25 + escaping),
              "escaping metals = Yield * FracZleaveDiskVal * stars, added as a completed double");
  return TEST_PASS;
}

static int test_yield_below_floor(void) {
  const double colds[2] = {0.0, 1.0e-9};
  for (int k = 0; k < 2; k++) {
    char msg[160];
    struct GalaxyData gal = yield_galaxy(colds[k], 0);
    struct GalaxyData central = yield_galaxy(1.0f, 0);
    struct MimicSageDiskYieldLocals l;
    mimic_sage_apply_disk_yield(&gal, &central, 0.0f, 2.0, 0.25, 0.25, &l);
    snprintf(msg, sizeof(msg), "ColdGas = %g: ColdGas <= 1e-8: the cold metals untouched",
             colds[k]);
    TEST_ASSERT(gal.MetalsColdGas == 0.5f, msg);
    snprintf(msg, sizeof(msg),
             "ColdGas = %g: all metals Yield * stars = 0.5 to the central's selected (CGM) metals",
             colds[k]);
    TEST_ASSERT(central.MetalsCGMgas == 0.125f + 0.5f && central.MetalsHotGas == 0.25f, msg);
    snprintf(msg, sizeof(msg), "ColdGas = %g: locals: below the floor, no FracZleaveDiskVal",
             colds[k]);
    TEST_ASSERT(l.coldgas_above_threshold == 0 && isnan(l.frac_z_leave_disk_val), msg);
  }
  return TEST_PASS;
}

static int test_yield_carriers(void) {
  /* The yield of the first test (0.1875 retained, 0.0625 escaping) offered to a cold gas of 1 and
   * a central of either Regime whose hot-phase gas is 2; the metals that find no room go to its
   * ejected gas of 1, and those that find none there are not made */
  static const struct {
    const char *name;
    double metals_cold, metals, metals_ejected;             /* before */
    double metals_cold_out, metals_out, metals_ejected_out; /* expected */
  } cases[] = {
      {"room for all", 0.5, 0.25, 0.125, 0.6875, 0.3125, 0.125},
      {"cold gas with room for part", 0.9375, 0.25, 0.125, 1.0, 0.3125, 0.25},
      {"both with room for part", 0.9375, 1.96875, 0.125, 1.0, 2.0, 0.28125},
      {"ejected gas with room for part", 1.0, 2.0, 0.875, 1.0, 2.0, 1.0},
      {"no carrier", 1.0, 2.0, 1.0, 1.0, 2.0, 1.0},
  };
  for (size_t run = 0; run < 2 * sizeof(cases) / sizeof(cases[0]); run++) {
    const size_t k = run / 2;
    const int regime = (int)(run % 2);
    char msg[160];
    snprintf(msg, sizeof(msg), "%s, central Regime %d", cases[k].name, regime);
    struct GalaxyData gal = yield_galaxy(1.0, 1 - regime);
    gal.MetalsColdGas = cases[k].metals_cold;
    struct GalaxyData central = yield_galaxy(1.0, regime);
    central.HotGas = central.CGMgas = 2.0;
    central.MetalsHotGas = central.MetalsCGMgas = cases[k].metals;
    central.EjectedGas = 1.0;
    central.MetalsEjectedGas = cases[k].metals_ejected;
    mimic_sage_apply_disk_yield(&gal, &central, 0.0f, 1.0, 0.25, 0.25, NULL);
    const double selected = regime == 0 ? central.MetalsCGMgas : central.MetalsHotGas;
    const double other = regime == 0 ? central.MetalsHotGas : central.MetalsCGMgas;
    TEST_ASSERT(gal.MetalsColdGas == cases[k].metals_cold_out && selected == cases[k].metals_out &&
                    other == cases[k].metals &&
                    central.MetalsEjectedGas == cases[k].metals_ejected_out,
                msg);
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: FFB feedback, H I block and disk yield (shared helpers)\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_ffb_feedback_valid_capped);
  TEST_RUN(test_ffb_feedback_valid_ejects);
  TEST_RUN(test_ffb_feedback_low_velocity_floor);
  TEST_RUN(test_ffb_feedback_invalid_vvir);
  TEST_RUN(test_ffb_feedback_invalid_redshift);
  TEST_RUN(test_ffb_feedback_stars_capped);
  TEST_RUN(test_ffb_feedback_no_balance);
  TEST_RUN(test_hi_paths);
  TEST_RUN(test_yield_above_floor_routing);
  TEST_RUN(test_yield_below_floor);
  TEST_RUN(test_yield_carriers);

  TEST_SUMMARY();
  return TEST_RESULT();
}
