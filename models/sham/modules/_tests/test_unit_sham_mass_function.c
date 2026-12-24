/**
 * @file    test_unit_sham_mass_function.c
 * @brief   Unit tests for the engine's mass functions (shared/sham_mass_function.h)
 *
 * Expected densities come from a separate program in decimal arithmetic, with 60 digits unless
 * noted:
 *
 * - between nodes (x0, y0) and (x1, y1) of log10 phi, with k = (y1 - y0) / (x1 - x0), the integral
 *   from x to x1 is (10^y1 - 10^y(x)) / (k ln 10), or 10^y1 (x1 - x) when k = 0
 * - each term of a Schechter function gives phi_i [F_i(120) - F_i(t)] with t = 10^(x - log10 Ms),
 *   b = alpha_i + 1 and F(t) = sum over k >= 0 of (-1)^k t^(k + b) / (k! (k + b)), the term with
 *   k + b = 0 being ln t (times its coefficient). The terms grow to about e^t and cancel, so each
 *   integral uses 60 digits more than the integer part of its upper limit in t: 180 up to 120 Ms.
 *   The values are the same with 250. Simpson's rule agrees to 1e-9 or better where compared.
 *
 * A test inverts the density above a chosen mass, so the exact answer is that mass. The exception
 * is test_shipped_target, which inverts chosen densities; its values come from Gauss-Legendre
 * quadrature and bisection in double precision.
 */

#include "framework/test_framework.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdbool.h>
#include <stdint.h>

/* Shared SHAM test fixture boilerplate (counters, log capture) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_mass_function.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

/** Largest error of an inverted mass, dex: far inside the 1e-5 dex the engine promises */
#define MASS_TOLERANCE 1.0e-8

/** log10 4: the shift of h^-2 masses between h = 0.5 and h = 1 */
#define LOG10_4 0.60205999132796239

/** Characteristic mass and normalisations of the Baldry et al. (2012) fit, at h = 0.7 */
#define BALDRY_LOG_MSTAR 10.66
#define BALDRY_PHI1 3.96e-3
#define BALDRY_PHI2 0.79e-3

/** Lowest mass of every Schechter function here */
#define LOWEST 8.0

/** A mass and the density above it */
struct Point {
  double log_mass;
  double above;
};

static int build_baldry(double alpha1, double alpha2, struct ShamMassFunction *f) {
  const struct ShamSchechter fit = {
      .log_mstar = BALDRY_LOG_MSTAR,
      .phi = {BALDRY_PHI1, BALDRY_PHI2},
      .alpha = {alpha1, alpha2},
      .hubble_ref = 0.7,
  };
  return sham_mass_function_schechter(&fit, LOWEST, 0.7, f);
}

/** Whether n(>m) and its inverse agree with a point; prints them when they do not */
static bool agrees(const struct ShamMassFunction *f, const struct Point *point) {
  double log_mass = -1.0;
  const bool found = sham_mass_function_inverse(f, point->above, &log_mass);
  const double above = sham_mass_function_above(f, point->log_mass);
  if (found && fabs(log_mass - point->log_mass) <= MASS_TOLERANCE &&
      fabs(above / point->above - 1.0) <= 1.0e-8) {
    return true;
  }
  fprintf(stderr, "log10 M = %.10f: found %d, inverse %.15g, density above %.17g, not %.17g\n",
          point->log_mass, found, log_mass, above, point->above);
  return false;
}

/**
 * @test   test_table_inverse
 * @brief  Rising, flat, falling and steep segments, and a very steep rise
 */
int test_table_inverse(void) {
  static const double mass[] = {8.0, 9.0, 10.0, 11.0, 11.5};
  static const double phi[] = {-3.0, -2.0, -2.0, -4.0, -12.0};
  static const struct Point points[] = {
      {8.0, 1.60611223630351165e-02},   /* the total */
      {8.25, 1.57231199098762930e-02},  /* rising */
      {8.9, 1.30456931533313031e-02},   /* rising */
      {9.5, 7.15247202590584864e-03},   /* flat */
      {10.75, 4.96676032924420148e-05}, /* falling as M^-2 */
      {11.1, 6.81811238798612077e-08},  /* falling as M^-16 */
      {11.2, 1.71260593799536299e-09},
  };
  static const double steep_mass[] = {8.0, 9.0, 9.5};
  static const double steep_phi[] = {-12.0, -2.0, -2.5};
  /* phi is 1e-8 of the total or more from log10 M = 8.153 */
  static const struct Point steep_points[] = {
      {8.35, 3.40387942554274238e-03},
      {8.7, 3.40344526839681319e-03},
      {8.99, 3.05890719371800998e-03},
  };

  struct ShamMassFunction f;
  TEST_ASSERT(sham_mass_function_log_linear(5, mass, phi, &f) == 0, "the function is built");
  for (size_t i = 0; i < COUNT(points); i++) {
    TEST_ASSERT(agrees(&f, &points[i]), "a table of all kinds of segment");
  }
  TEST_ASSERT(sham_mass_function_above(&f, 7.0) == sham_mass_function_total(&f),
              "nothing lies below the first mass");
  TEST_ASSERT(sham_mass_function_above(&f, 11.5) == 0.0, "nothing lies above the last mass");
  /* flat from 9.25 to 9.75 at 10^-2, and nothing beyond the last mass */
  TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_between(&f, 9.25, 9.75), 5.0e-3, 1.0e-15,
                           "a density between two masses");
  TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_between(&f, 8.25, 20.0), 1.57231199098762930e-02,
                           1.0e-14, "a density across segments");
  sham_mass_function_free(&f);

  TEST_ASSERT(sham_mass_function_log_linear(3, steep_mass, steep_phi, &f) == 0,
              "the steep function is built");
  for (size_t i = 0; i < COUNT(steep_points); i++) {
    TEST_ASSERT(agrees(&f, &steep_points[i]), "a rise of ten decades in one dex");
  }
  sham_mass_function_free(&f);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_schechter_inverse
 * @brief  Slopes of Baldry et al. (2012), exactly -1, below -1, and at the edge of the domain
 *
 * The last point of each row is where the density is one object in 10^12 Mpc^3.
 */
int test_schechter_inverse(void) {
  static const struct {
    const char *name;
    double alpha[2];
    struct Point points[6];
  } cases[] = {
      {"alpha = -0.35 and -1.47",
       {-0.35, -1.47},
       {{8.0, 3.25173247822879777e-02},
        {8.003, 3.24200965482427730e-02},
        {9.0, 1.24940231180947631e-02},
        {10.66, 1.33714901433656073e-03},
        {11.5, 1.94369630805419642e-06},
        {11.98271473351029, 1.0e-12}}},
      {"alpha2 = -1",
       {-0.35, -1.0},
       {{8.0, 9.75456026648889411e-03},
        {8.003, 9.74860453833881896e-03},
        {9.0, 7.56103102831312632e-03},
        {10.66, 1.36806848549061132e-03},
        {11.5, 2.00552022432133232e-06},
        {11.98312436477842, 1.0e-12}}},
      {"alpha = -1.47 and -2.5",
       {-1.47, -2.5},
       {{8.0, 5.25091229258702175e+00},
        {8.003, 5.19749008560350045e+00},
        {9.0, 1.91487933240740538e-01},
        {10.66, 8.13697016203867294e-04},
        {11.5, 1.96252914416851313e-07},
        {11.91044481190350, 1.0e-12}}},
      {"alpha2 = -1.001",
       {-0.35, -1.001},
       {{8.0, 9.76863892017424025e-03},
        {8.003, 9.76264975767336153e-03},
        {9.0, 7.56611037833387293e-03},
        {10.66, 1.36799121748282519e-03},
        {11.5, 2.00531535220621513e-06},
        {11.98312273260794, 1.0e-12}}},
      {"alpha2 = -2.001",
       {-0.35, -2.001},
       {{8.0, 3.63138118002547805e-01},
        {8.003, 3.60642036138271727e-01},
        {9.0, 3.78253489962101161e-02},
        {10.66, 1.31202662423200115e-03},
        {11.5, 1.91839939839283086e-06},
        {11.98261238310282, 1.0e-12}}},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    struct ShamMassFunction f;
    TEST_ASSERT(build_baldry(cases[i].alpha[0], cases[i].alpha[1], &f) == 0, cases[i].name);
    for (size_t k = 0; k < COUNT(cases[i].points); k++) {
      TEST_ASSERT(agrees(&f, &cases[i].points[k]), cases[i].name);
    }
    /* the function ends at 120 Ms: 10.66 + log10 120 */
    TEST_ASSERT(sham_mass_function_above(&f, 12.7391) > 0.0, "objects just below 120 Ms");
    TEST_ASSERT(sham_mass_function_above(&f, 12.7392) == 0.0, "none above 120 Ms");
    sham_mass_function_free(&f);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_schechter_cell_means
 * @brief  The mean in a cell at the lowest mass, at Ms and at 10 and 50 Ms, to 1e-10
 *
 * The means are phi_i [F_i(t1) - F_i(t0)] summed over both terms and divided by the cell's width.
 */
int test_schechter_cell_means(void) {
  static const struct {
    const char *name;
    double alpha[2];
    struct {
      double low, width, mean;
    } cells[5];
  } cases[] = {
      {"alpha = -0.35 and -1.47",
       {-0.35, -1.47},
       {{8.0, 0.0125, 3.22447785852455343e-02},
        {10.66, 0.0125, 3.99224870686553952e-03},
        {11.66, 0.0125, 1.64323393709193671e-06},
        {12.359, 0.0125, 1.18725168858324223e-23},
        {10.66, 0.0001, 4.02335171759071915e-03}}},
      {"alpha2 = -1",
       {-0.35, -1.0},
       {{8.0, 0.0125, 1.98641118283669239e-03},
        {10.66, 0.0125, 3.99666824519771986e-03},
        {11.66, 0.0125, 1.69077435151711065e-06},
        {12.359, 0.0125, 1.20278081047093721e-23},
        {10.66, 0.0001, 4.02338792100341829e-03}}},
      {"alpha = -1.47 and -2.5",
       {-1.47, -2.5},
       {{8.0, 0.0125, 1.75202911824560417e+01},
        {10.66, 0.0125, 3.92957908185978533e-03},
        {11.66, 0.0125, 1.23172202006390683e-07},
        {12.359, 0.0125, 1.46810018512499207e-25},
        {10.66, 0.0001, 4.02283991389396599e-03}}},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    struct ShamMassFunction f;
    TEST_ASSERT(build_baldry(cases[i].alpha[0], cases[i].alpha[1], &f) == 0, cases[i].name);
    for (size_t k = 0; k < COUNT(cases[i].cells); k++) {
      const double low = cases[i].cells[k].low;
      const double high = low + cases[i].cells[k].width;
      const double mean = sham_mass_function_between(&f, low, high) / (high - low);
      if (!(fabs(mean / cases[i].cells[k].mean - 1.0) <= 1.0e-10)) {
        fprintf(stderr, "%s, cell at %g: mean %.17g, not %.17g\n", cases[i].name, low, mean,
                cases[i].cells[k].mean);
        TEST_ASSERT(0, cases[i].name);
      }
    }
    sham_mass_function_free(&f);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_schechter_hubble
 * @brief  Published values at h = 0.5 used at h = 1: masses fall by 4 and densities rise by 8
 *
 * The lowest mass is already at the simulation's h, so it is given 4 times lower to cover the same
 * part of the function; the densities are then 8 times those of test_schechter_inverse.
 */
int test_schechter_hubble(void) {
  const struct ShamSchechter fit = {
      .log_mstar = BALDRY_LOG_MSTAR,
      .phi = {BALDRY_PHI1, BALDRY_PHI2},
      .alpha = {-0.35, -1.47},
      .hubble_ref = 0.5,
  };
  static const struct Point points[] = {
      {8.0 - LOG10_4, 8.0 * 3.25173247822879777e-02},
      {10.66 - LOG10_4, 8.0 * 1.33714901433656073e-03},
  };
  struct ShamMassFunction f;
  TEST_ASSERT(sham_mass_function_schechter(&fit, LOWEST - LOG10_4, 1.0, &f) == 0,
              "the function is built");
  for (size_t i = 0; i < COUNT(points); i++) {
    TEST_ASSERT(agrees(&f, &points[i]), "a converted Schechter function");
  }
  sham_mass_function_free(&f);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_shipped_target
 * @brief  The target of the package's run files at two simulations' h, from rank 0 of micro-Uchuu
 * to 10^-30 per Mpc^3, and on both sides of the total
 */
int test_shipped_target(void) {
  static const struct {
    const char *name;
    double hubble;
    double density;
    bool assigned;
    double log_mass;
  } cases[] = {
      {"rank 0 of micro-Uchuu", 0.6774, 1.554195e-7, true, 11.6546209268},
      {"rank 5 of micro-Uchuu", 0.6774, 1.709615e-6, true, 11.5302915139},
      {"1e-4", 0.6774, 1.0e-4, true, 11.1850160174},
      {"1e-3", 0.6774, 1.0e-3, true, 10.7489435954},
      {"1e-2", 0.6774, 1.0e-2, true, 9.1640972524},
      {"just below the total", 0.6774, 3.0316e-2, true, 8.0001294646},
      {"just above the total", 0.6774, 3.0323e-2, false, 0.0},
      {"1e-12", 0.6774, 1.0e-12, true, 12.0092145987},
      {"1e-30", 0.6774, 1.0e-30, true, 12.4808937088},
      {"1e-4 at h = 0.73", 0.73, 1.0e-4, true, 11.1474393675},
      {"above the total at h = 0.73", 0.73, 5.0e-2, false, 0.0},
  };
  /* at h = 0.6774 */
  static const struct Point above[] = {
      {8.0, 3.0319926719e-2},  {9.0, 1.1623026717e-2},  {10.0, 4.3700591028e-3},
      {11.0, 3.3986403777e-4}, {11.5, 2.7936619557e-6},
  };
  const struct ShamSchechter fit = {
      .log_mstar = BALDRY_LOG_MSTAR,
      .phi = {BALDRY_PHI1, BALDRY_PHI2},
      .alpha = {-0.35, -1.47},
      .hubble_ref = 0.7,
  };
  struct ShamMassFunction f;
  for (size_t i = 0; i < COUNT(cases); i++) {
    TEST_ASSERT(sham_mass_function_schechter(&fit, LOWEST, cases[i].hubble, &f) == 0,
                "the function is built");
    double log_mass = -1.0;
    const bool assigned = sham_mass_function_inverse(&f, cases[i].density, &log_mass);
    TEST_ASSERT_EQUAL(assigned, cases[i].assigned, cases[i].name);
    TEST_ASSERT_DOUBLE_EQUAL(log_mass, assigned ? cases[i].log_mass : -1.0, MASS_TOLERANCE,
                             cases[i].name);
    sham_mass_function_free(&f);
  }
  TEST_ASSERT(sham_mass_function_schechter(&fit, LOWEST, 0.6774, &f) == 0, "the function is built");
  for (size_t i = 0; i < COUNT(above); i++) {
    TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_above(&f, above[i].log_mass) / above[i].above, 1.0,
                             1.0e-9, "the density above a mass");
  }
  sham_mass_function_free(&f);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_schechter_domain
 * @brief  Which slopes are supported, and the refusal of every other value that gives no function
 */
int test_schechter_domain(void) {
  static const struct {
    double alpha;
    bool supported;
  } slopes[] = {
      {-0.35, true},           {3.0, true},      {-0.999, true},   {-1.0, true},
      {-1.001, true},          {-1.999, true},   {-2.001, true},   {-2.5, true},
      {-2.999, true},          {-0.9995, false}, {-1.0005, false}, {-1.9995, false},
      {-2.0, false},           {-2.0005, false}, {-3.0, false},    {NAN, false},
      {-1.0 + 1.0e-15, false},
  };
  char expected[64];
  for (size_t i = 0; i < COUNT(slopes); i++) {
    for (int which = 0; which < 2; which++) {
      struct ShamMassFunction f;
      const double alpha = slopes[i].alpha;
      TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
      const int rc = (which == 0) ? build_baldry(alpha, -1.47, &f) : build_baldry(-0.35, alpha, &f);
      const char *log = sham_captured_log();
      snprintf(expected, sizeof(expected), "slope alpha%d = %.17g is not supported", which + 1,
               alpha);
      const bool named = strstr(log, expected) != NULL;
      if ((rc == 0) != slopes[i].supported || named == slopes[i].supported) {
        fprintf(stderr, "alpha%d = %.17g: status %d, log: %s\n", which + 1, alpha, rc, log);
        TEST_ASSERT(0, "a slope is supported, or refused with its value");
      }
      sham_mass_function_free(&f);
    }
  }

  const struct ShamSchechter good = {
      .log_mstar = 10.66, .phi = {1.0e-3, 0.0}, .alpha = {-0.35, -1.47}, .hubble_ref = 0.7};
  struct ShamSchechter negative = good;
  negative.phi[1] = -1.0e-3;
  struct ShamSchechter empty = good;
  empty.phi[0] = 0.0;
  struct ShamSchechter no_hubble = good;
  no_hubble.hubble_ref = 0.0;
  const struct {
    const char *name;
    const struct ShamSchechter *fit;
    double lowest;
    double hubble;
    int status;
  } cases[] = {
      {"one power law alone", &good, 8.0, 0.7, 0},
      {"a negative normalisation", &negative, 8.0, 0.7, -1},
      {"no objects", &empty, 8.0, 0.7, -1},
      {"h_ref = 0", &no_hubble, 8.0, 0.7, -1},
      {"a negative h", &good, 8.0, -0.7, -1},
      {"a lowest mass above 120 Ms", &good, 13.0, 0.7, -1},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    struct ShamMassFunction f;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_mass_function_schechter(cases[i].fit, cases[i].lowest, cases[i].hubble, &f);
    sham_captured_log();
    TEST_ASSERT(rc == cases[i].status, cases[i].name);
    sham_mass_function_free(&f);
  }

  /* a lowest mass just above the highest, 120 Ms: the message must tell them apart */
  const double highest = good.log_mstar + log10(120.0);
  const double lowest = highest + 1.0e-9;
  struct ShamMassFunction f;
  char expected_mass[128];
  snprintf(expected_mass, sizeof(expected_mass),
           "lowest log10 M = %.17g is not below the highest, %.17g,", lowest, highest);
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int too_high = sham_mass_function_schechter(&good, lowest, good.hubble_ref, &f);
  TEST_ASSERT(strstr(sham_captured_log(), expected_mass) != NULL && too_high == -1,
              "the two masses are given in full");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_schechter_extreme_factors
 * @brief  A power of M / Ms that overflows on its own, with a tiny normalisation and with none
 *
 * From 100 to 120 Ms the first term reaches (M/Ms)^173.5 = 10^361 and its normalisation is 3e-308:
 * their product is ordinary. The second term is 0.001 [E1(100) - E1(120)] with E1 the exponential
 * integral, and is all there is when the first has no normalisation.
 */
int test_schechter_extreme_factors(void) {
  static const struct {
    const char *name;
    double phi1;
    double total;
  } cases[] = {
      {"a tiny normalisation", 3.0e-308, 2.26470722984332101e-01},
      {"no normalisation", 0.0, 3.68359775534470680e-49},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    const struct ShamSchechter fit = {.log_mstar = 10.0,
                                      .phi = {cases[i].phi1, 0.001},
                                      .alpha = {172.5, -1.0},
                                      .hubble_ref = 0.7};
    struct ShamMassFunction f;
    TEST_ASSERT(sham_mass_function_schechter(&fit, 12.0, 0.7, &f) == 0, cases[i].name);
    TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(&f) / cases[i].total, 1.0, 1.0e-10,
                             cases[i].name);
    sham_mass_function_free(&f);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_density_at_the_total
 * @brief  The same answer at the total however the same function is cut into rows
 *
 * log10 phi falls with slope -1/2 from -2 to -3 over 8 to 10, then with slope -2 to -5 at 11. The
 * total is [(10^-2 - 10^-3) / 0.5 + (10^-3 - 10^-5) / 2] / ln 10 = 0.018495 / ln 10.
 */
int test_density_at_the_total(void) {
  static const double coarse_mass[] = {8.0, 10.0, 11.0};
  static const double coarse_phi[] = {-2.0, -3.0, -5.0};
  static const double fine_mass[] = {8.0, 8.5, 9.0, 9.125, 9.5, 10.0, 10.25, 10.5, 11.0};
  static const double fine_phi[] = {-2.0, -2.25, -2.5, -2.5625, -2.75, -3.0, -3.5, -4.0, -5.0};
  const double total = 0.0080322764428006426;

  struct ShamMassFunction tables[2];
  TEST_ASSERT(sham_mass_function_log_linear(3, coarse_mass, coarse_phi, &tables[0]) == 0 &&
                  sham_mass_function_log_linear(9, fine_mass, fine_phi, &tables[1]) == 0,
              "both tables are built");
  for (int i = 0; i < 2; i++) {
    TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(&tables[i]) / total, 1.0, 1.0e-14,
                             "the total");
    double log_mass = -1.0;
    TEST_ASSERT(sham_mass_function_inverse(&tables[i], total, &log_mass), "assigned at the total");
    TEST_ASSERT_DOUBLE_EQUAL(log_mass, 8.0, MASS_TOLERANCE, "the lower end at the total");
    log_mass = -1.0;
    TEST_ASSERT(sham_mass_function_inverse(&tables[i], total * (1.0 + 1.0e-10), &log_mass),
                "assigned one part in 10^10 above the total");
    TEST_ASSERT(log_mass == 8.0, "exactly the lower end above the total");
    log_mass = -1.0;
    TEST_ASSERT(!sham_mass_function_inverse(&tables[i], total * (1.0 + 1.0e-8), &log_mass),
                "not assigned one part in 10^8 above the total");
    TEST_ASSERT(!sham_mass_function_inverse(&tables[i], NAN, &log_mass),
                "nor at a density that is not a number");
    TEST_ASSERT(log_mass == -1.0, "no mass is written when none is assigned");
    sham_mass_function_free(&tables[i]);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_steps
 * @brief  Cells of constant density, one of them empty: heights 2, 0 and 4 over 9, 9.5, 10, 10.25
 *
 * Densities above the edges are 2, 1, 1 and 0. The empty cell holds no objects, so the density 1 is
 * reached at its upper edge, the highest mass that has it.
 */
int test_steps(void) {
  static const double edge[] = {9.0, 9.5, 10.0, 10.25};
  static const double height[] = {2.0, 0.0, 4.0};
  static const struct Point points[] = {{9.25, 1.5}, {10.0, 1.0}, {10.125, 0.5}};
  struct ShamMassFunction f;
  TEST_ASSERT(sham_mass_function_steps(3, edge, height, &f) == 0, "the function is built");
  for (size_t i = 0; i < COUNT(points); i++) {
    TEST_ASSERT(agrees(&f, &points[i]), "cells of constant density");
  }
  sham_mass_function_free(&f);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_bad_nodes
 * @brief  Nodes that give no mass function are refused and leave nothing allocated
 */
int test_bad_nodes(void) {
  static const struct {
    const char *name;
    int num_nodes;
    double mass[3];
    double phi[3];
  } cases[] = {
      {"one node", 1, {8.0}, {-2.0}},
      {"equal masses", 3, {8.0, 9.0, 9.0}, {-2.0, -2.0, -2.0}},
      {"masses that fall", 3, {8.0, 9.0, 8.5}, {-2.0, -2.0, -2.0}},
      {"a mass that is not a number", 3, {8.0, NAN, 9.0}, {-2.0, -2.0, -2.0}},
      {"a density that is not a number", 3, {8.0, 8.5, 9.0}, {-2.0, NAN, -2.0}},
      {"a density that overflows", 3, {8.0, 8.5, 9.0}, {-2.0, 400.0, -2.0}},
  };
  const size_t before = memory_category_bytes(MEM_UTILITY);
  for (size_t i = 0; i < COUNT(cases); i++) {
    struct ShamMassFunction f;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc =
        sham_mass_function_log_linear(cases[i].num_nodes, cases[i].mass, cases[i].phi, &f);
    sham_captured_log();
    TEST_ASSERT(rc == -1, cases[i].name);
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, cases[i].name);
  }
  return TEST_PASS;
}

/**
 * @test   test_ranks_and_stored_masses
 * @brief  The density of a rank, the stored unit, and masses that a float cannot hold
 */
int test_ranks_and_stored_masses(void) {
  /* (100 / 0.5)^3 = 8e6; (0 + 1/2) / 8e6 and (3 + 1/2) / 8e6 */
  const double volume = sham_box_volume(100.0, 0.5);
  TEST_ASSERT_DOUBLE_EQUAL(volume, 8.0e6, 1.0e-6, "the volume");
  TEST_ASSERT_DOUBLE_EQUAL(sham_rank_density(0, volume), 6.25e-8, 1.0e-20, "rank 0");
  TEST_ASSERT_DOUBLE_EQUAL(sham_rank_density(3, volume), 4.375e-7, 1.0e-19, "rank 3");

  /* 10^10.5 x 0.7 / 1e10 = 0.7 sqrt(10) */
  float mass = -1.0f;
  TEST_ASSERT(sham_stored_mass(10.5, 0.7, &mass) == 0, "an ordinary mass is stored");
  TEST_ASSERT_DOUBLE_EQUAL((double)mass, 2.2135943621178655, 2.0e-7, "its value");
  /* 0.7 x 10^38.5 = 2.21e38, below the largest float, 3.40e38 */
  TEST_ASSERT(sham_stored_mass(48.5, 0.7, &mass) == 0 && isfinite(mass), "near the largest float");

  static const struct {
    double log_mass;
    const char *message;
  } refused[] = {
      {49.0, "log10 M = 49 at h = 0.7 is 7e+38"},
      {-40.0, "log10 M = -40 at h = 0.7 is 7e-51"},
      {400.0, "log10 M = 400 at h = 0.7 is inf"},
      {NAN, "at h = 0.7 is nan"},
  };
  for (size_t i = 0; i < COUNT(refused); i++) {
    mass = -1.0f;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_stored_mass(refused[i].log_mass, 0.7, &mass);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc == -1 && mass == -1.0f, refused[i].message);
    TEST_ASSERT(strstr(log, refused[i].message) != NULL, refused[i].message);
  }
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM mass functions\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_table_inverse);
  TEST_RUN(test_schechter_inverse);
  TEST_RUN(test_schechter_cell_means);
  TEST_RUN(test_schechter_hubble);
  TEST_RUN(test_shipped_target);
  TEST_RUN(test_schechter_domain);
  TEST_RUN(test_schechter_extreme_factors);
  TEST_RUN(test_density_at_the_total);
  TEST_RUN(test_steps);
  TEST_RUN(test_bad_nodes);
  TEST_RUN(test_ranks_and_stored_masses);

  TEST_SUMMARY();
  return TEST_RESULT();
}
