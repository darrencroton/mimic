/**
 * @file    test_unit_sage26rate_record_rates.c
 * @brief   Unit tests for the output rates of star formation, outflow, cooling and heating, and for
 *          the values that describe the end of the interval
 *
 * Test cases:
 *   - test_formulas: StarFormationRate, SupernovaOutflowRate, Cooling, Heating and
 *     RadioModeBHaccretionMass take the values worked out by hand from given masses
 *   - test_rates_of_an_integrated_snapshot: through the pipeline, with several substeps and in two
 *     snapshots, the first three equal the formulas applied to the observers' amounts, once per
 *     snapshot, and the observers hold the mass that moved
 *   - test_state_at_the_end: the six values that describe the end of the interval against values
 *     worked out by hand, in the units they are written in
 *   - test_state_at_full_suppression: where the radio mode stops the radiative cooling of the hot
 *     gas, mdot_cool is exactly 0 and mdot_stream the whole flux, and a CGM beside it cools as if
 *     alone
 *   - test_parts_of_the_flux: for no, some and only cold streams, with and without present and past
 *     heating, the law's two parts sum to the flux of the hot gas to 1e-12, and mdot_cool and
 *     mdot_stream equal them to 1e-6
 *   - test_state_without_the_cooling_law: without sage26rate_cooling, nothing cools
 *   - test_cold_gas_state: MassLoading, H2gas and H1gas against values worked out by hand, in a
 *     feedback-free burst and out of it, for galaxies that can form stars and that cannot, and in a
 *     run with and without the star formation law
 *   - test_star_formation_of_a_disc: through the pipeline, StarFormationRate and
 *     SupernovaOutflowRate of a burst whose stars and reheated gas have a closed form
 *   - test_rates_count_each_event_once: both rates for the star formation of the disc, for bursts
 *     and for the two in one snapshot, against the mass the galaxy gained in stars and lost in gas
 *   - test_placement: start-up refuses every place but a single entry in post_timestep
 *   - test_recycle_fraction: start-up refuses a RecycleFraction of 1
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"
#include "modules/sage26rate_cooling/sage26rate_cooling.h"

extern int sage26rate_record_rates_init(void);
extern int sage26rate_record_rates_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

#define RECORD_RATES "sage26rate_record_rates"

/** An empty pipeline in Mimic's units with the recording module in post_timestep */
static void configure(void) {
  rate_pipeline_reset();
  set_test_units(0.73);
  sage26rate_test_append_model_parameter("RecycleFraction", "0.43");
  test_post_timestep_add(RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
}

/** The same with the cooling law in the rate phase */
static void configure_with_cooling(void) {
  configure();
  sage26rate_test_append_model_parameter("MShockMsun", "6.0e11");
  sage26rate_test_append_model_parameter("RadioModeEfficiency", "0.08");
  test_phase_add("before", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage26rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
}

int test_formulas(void) {
  static const struct {
    const char *name;
    double vvir, dt, cooled, accreted;
    double disc_stars, burst_rate, disc_reheated, burst_reheated;
    double cooling, heating, sfr, outflow;
  } rows[] = {
      /* 0.5 * 200^2 * 3 / 0.5, 0.5 * 1.7956e10 * 2e-5 / 0.5, 6 + 1.14 / 0.57 / 0.5, (4 + 1) / 0.5
       */
      {"all", 200.0, 0.5, 3.0, 2.0e-5, 1.14, 6.0, 4.0, 1.0, 120000.0, 359120.0, 10.0, 10.0},
      {"cooling alone", 100.0, 0.25, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 20000.0, 0.0, 0.0, 0.0},
      {"heating alone", 100.0, 0.25, 0.0, 1.0e-5, 0.0, 0.0, 0.0, 0.0, 0.0, 359120.0, 0.0, 0.0},
      {"disc stars alone", 200.0, 0.25, 0.0, 0.0, 0.57, 0.0, 3.0, 0.0, 0.0, 0.0, 4.0, 12.0},
      {"a burst alone", 200.0, 0.25, 0.0, 0.0, 0.0, 7.0, 0.0, 4.0, 0.0, 0.0, 7.0, 16.0},
      {"nothing moved", 200.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
      {"no interval", 200.0, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
      {"an interval of length 0", 200.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
  };
  configure();
  TEST_ASSERT(sage26rate_record_rates_init() == 0, "init should succeed");
  struct ModuleContext ctx = {.params = &MimicConfig};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.CooledGas = rows[i].cooled;
    galaxy.RadioModeAccretedGas = rows[i].accreted;
    galaxy.DiscStarsFormed = rows[i].disc_stars;
    galaxy.ReheatedGas = rows[i].disc_reheated;
    /* A burst leaves its rate of stars, and its reheated mass not yet over dT */
    galaxy.StarFormationRate = (float)rows[i].burst_rate;
    galaxy.SupernovaOutflowRate = (float)rows[i].burst_reheated;
    struct Halo halo = {.Vvir = rows[i].vvir, .dT = rows[i].dt, .galaxy = &galaxy};
    TEST_ASSERT(sage26rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");
    CASE_ASSERT(fabs(galaxy.Cooling - rows[i].cooling) <= 1e-9, rows[i].name, "Cooling");
    CASE_ASSERT(fabs(galaxy.Heating - rows[i].heating) <= 1e-9, rows[i].name, "Heating");
    CASE_ASSERT(galaxy.RadioModeBHaccretionMass == (float)rows[i].accreted, rows[i].name,
                "RadioModeBHaccretionMass");
    CASE_ASSERT(fabs(galaxy.StarFormationRate - rows[i].sfr) <= 1e-5, rows[i].name,
                "StarFormationRate");
    CASE_ASSERT(fabs(galaxy.SupernovaOutflowRate - rows[i].outflow) <= 1e-5, rows[i].name,
                "SupernovaOutflowRate");
  }
  test_free_post_timestep();
  check_memory_leaks();
  return TEST_PASS;
}

/* A central, a satellite and an orphan with intervals of their own, a galaxy at its first snapshot
 * and a consumed one. The black holes are small enough for some gas to cool past them. */
int test_rates_of_an_integrated_snapshot(void) {
  enum { ROWS = 5, SENTINEL = 3, CONSUMED = 4, SUBSTEPS = 4 };
  static const int types[ROWS] = {0, 1, 2, 0, 3};
  static const double intervals[ROWS] = {0.0004, 0.0006, 0.0005, -1.0, 0.0004};
  static const double hot[ROWS] = {5.0, 1.0, 0.2, 1.0, 1.0};
  static const double cgm[ROWS] = {0.0, 0.5, 0.1, 0.0, 1.0};
  static const double black_holes[ROWS] = {1.0e-6, 5.0e-7, 1.0e-7, 1.0e-6, 1.0e-6};
  static const char *const names[ROWS] = {"central", "satellite", "orphan", "first snapshot",
                                          "consumed"};

  configure_with_cooling();
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, ROWS, SUBSTEPS);
  group.ctx.redshift = 1.5;
  for (int i = 0; i < ROWS; i++) {
    struct Halo *h = &group.ws.halos[i];
    h->Type = types[i];
    h->SnapNum = i == SENTINEL ? -1 : 4;
    h->dT = intervals[i];
    h->Mvir = types[i] == 2 ? 0.0 : 100.0;
    h->Vvir = 170.0 - 20.0 * i;
    h->Rvir = h->Vvir * 0.001;
    h->galaxy->Regime = i % 2;
    h->galaxy->HotGas = hot[i];
    h->galaxy->MetalsHotGas = 0.01 * hot[i];
    h->galaxy->CGMgas = cgm[i];
    h->galaxy->MetalsCGMgas = 0.005 * cgm[i];
    h->galaxy->BlackHoleMass = black_holes[i];
  }

  for (int snapshot = 0; snapshot < 2; snapshot++) {
    double cold_before[ROWS], black_hole_before[ROWS];
    for (int i = 0; i < ROWS; i++) {
      cold_before[i] = group.ws.halos[i].galaxy->ColdGas;
      black_hole_before[i] = group.ws.halos[i].galaxy->BlackHoleMass;
    }
    rate_group_run_snapshot(&group);

    for (int i = 0; i < ROWS; i++) {
      const struct Halo *h = &group.ws.halos[i];
      const struct GalaxyData *g = h->galaxy;
      if (i == SENTINEL || i == CONSUMED) {
        CASE_ASSERT(g->Cooling == 0.0 && g->Heating == 0.0 && g->RadioModeBHaccretionMass == 0.0f &&
                        g->HotGas == hot[i] && g->CGMgas == cgm[i],
                    names[i], "nothing moves and nothing is recorded");
        continue;
      }
      const double cooling = h->Vvir * h->Vvir * g->CooledGas / (2.0 * h->dT);
      const double heating = 1.34e5 * 1.34e5 * g->RadioModeAccretedGas / (2.0 * h->dT);
      CASE_ASSERT(g->CooledGas > 0.0 && g->RadioModeAccretedGas > 0.0, names[i], "gas moved");
      CASE_ASSERT(fabs(g->Cooling - cooling) <= 1e-14 * cooling, names[i], "Cooling, once");
      CASE_ASSERT(fabs(g->Heating - heating) <= 1e-14 * heating, names[i], "Heating, once");
      CASE_ASSERT(g->RadioModeBHaccretionMass == (float)g->RadioModeAccretedGas, names[i],
                  "RadioModeBHaccretionMass, once");
      /* The observers and the reservoirs gain the same amounts, each summed on its own */
      CASE_ASSERT(fabs(g->ColdGas - cold_before[i] - g->CooledGas) <= 1e-13 * hot[i], names[i],
                  "CooledGas is what the cold gas gained");
      CASE_ASSERT(fabs(g->BlackHoleMass - black_hole_before[i] - g->RadioModeAccretedGas) <=
                      1e-10 * g->RadioModeAccretedGas,
                  names[i], "RadioModeAccretedGas is what the black hole gained");
      /* The satellite's CGM is part of what cooled; the orphan's stays */
      CASE_ASSERT(cgm[i] == 0.0 || (g->CGMgas < cgm[i]) == (types[i] != 2), names[i],
                  "the CGM cools in a halo with mass");
    }
  }

  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

/* Hot gas of 2 at solar metallicity (x = 0.104597003) and metal-free CGM of 3 (x = 2.451993084) in
 * a halo with Vvir = 170, Rvir = 0.17 and Mvir = 100 at z = 1.5, around a black hole of 1e-6 at an
 * efficiency of 0.08 and h = 0.73.
 *
 *     hot gas:  t_dyn = 0.001, rcool / (2 Rvir) = 0.252718399, f_s = 0.595776990,
 *               S = 2 * 595.776990 = 1191.55398, C = 2 * 0.404223010 * 252.718399 = 204.309184,
 *               b A = 621314.879 * 8.71161557e-7 = 0.541265526, R = C - b A = 203.767919
 *     CGM:      t_cool = 0.0123081228, t_ff = 0.00151153571, flux = 3 * 72.3606879 = 217.082064
 *
 * A flux of 1 is 1e10 * 3.155e16 / 3.08568e19 = 1.02246506e7 Msun/Gyr, and 0.0102246506 Msun/yr. An
 * internal time of 1 is 3.08568e19 / 3.155e16 = 978.028526 Gyr/h. An orphan has no halo mass, so no
 * streams: R = 2 * 252.718399 - 0.541265526 = 504.895532. */
int test_state_at_the_end(void) {
  static const double T_HOT = 0.97802852614897, RATIO = 0.50543679884838;
  static const double T_CGM = 12.037695241896, T_FF = 1.4783250443644;
  static const double HOT_RATE = 1.4266678947346e10, CGM_RATE = 2.2195882637506e9;
  static const double STREAM = 12.183223167005, RADIATED = 2.0834557803409;
  static const double ORPHAN_RATE = 5.1623804389342e9, ORPHAN_RADIATED = 5.1623804389342;
  const struct {
    const char *name;
    int regime;
    double mvir, hot, cgm;
    double cooling_rate, mdot_cool, mdot_stream, tcool, tff, ratio;
  } rows[] = {
      {"hot gas only, Regime 1", 1, 100.0, 2.0, 0.0, HOT_RATE, RADIATED, STREAM, T_HOT, -1.0,
       RATIO},
      {"hot gas only, Regime 0", 0, 100.0, 2.0, 0.0, HOT_RATE, RADIATED, STREAM, T_HOT, -1.0,
       RATIO},
      {"CGM only, Regime 0", 0, 100.0, 0.0, 3.0, CGM_RATE, 0.0, 0.0, T_CGM, T_FF, -1.0},
      {"CGM only, Regime 1", 1, 100.0, 0.0, 3.0, CGM_RATE, 0.0, 0.0, T_CGM, T_FF, -1.0},
      {"both, Regime 0", 0, 100.0, 2.0, 3.0, HOT_RATE + CGM_RATE, RADIATED, STREAM, T_CGM, T_FF,
       -1.0},
      {"both, Regime 1", 1, 100.0, 2.0, 3.0, HOT_RATE + CGM_RATE, RADIATED, STREAM, T_HOT, -1.0,
       RATIO},
      {"both, no Regime set", -1, 100.0, 2.0, 3.0, HOT_RATE + CGM_RATE, RADIATED, STREAM, T_HOT,
       -1.0, RATIO},
      {"both, Regime 0, an orphan", 0, 0.0, 2.0, 3.0, ORPHAN_RATE, ORPHAN_RADIATED, 0.0, T_HOT,
       -1.0, RATIO},
      {"neither, Regime 0", 0, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0, -1.0},
      {"neither, Regime 1", 1, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0, -1.0},
      {"CGM only, an orphan", 0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.0, -1.0, -1.0},
  };
  /* The tables' single precision, and that of the outputs */
  const double tolerance = 3.0e-6;
  configure_with_cooling();
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct ModuleContext ctx = {.redshift = 1.5, .params = &MimicConfig};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.Regime = rows[i].regime;
    galaxy.HotGas = rows[i].hot;
    galaxy.MetalsHotGas = 0.02 * rows[i].hot;
    galaxy.CGMgas = rows[i].cgm;
    galaxy.BlackHoleMass = 1.0e-6;
    /* Values left by an earlier snapshot */
    galaxy.CoolingRate = galaxy.mdot_cool = galaxy.mdot_stream = 77.0f;
    galaxy.tcool = galaxy.tff = galaxy.RcoolToRvir = 77.0f;
    struct Halo halo = {
        .Mvir = rows[i].mvir, .Rvir = 0.17, .Vvir = 170.0, .dT = 0.001, .galaxy = &galaxy};
    TEST_ASSERT(sage26rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");

    const struct {
      const char *field;
      double value, expected;
    } fields[] = {{"CoolingRate", galaxy.CoolingRate, rows[i].cooling_rate},
                  {"mdot_cool", galaxy.mdot_cool, rows[i].mdot_cool},
                  {"mdot_stream", galaxy.mdot_stream, rows[i].mdot_stream},
                  {"tcool", galaxy.tcool, rows[i].tcool},
                  {"tff", galaxy.tff, rows[i].tff},
                  {"RcoolToRvir", galaxy.RcoolToRvir, rows[i].ratio}};
    for (size_t k = 0; k < sizeof(fields) / sizeof(fields[0]); k++) {
      CASE_ASSERT(fabs(fields[k].value - fields[k].expected) <=
                      tolerance * fabs(fields[k].expected),
                  rows[i].name, fields[k].field);
    }
    CASE_ASSERT(galaxy.HotGas == rows[i].hot && galaxy.CGMgas == rows[i].cgm, rows[i].name,
                "recording moves no gas");
  }
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* A black hole of 1 could accrete far more than it takes to stop the radiative cooling at every
 * content here. Of the hot gas only the streams are left, f_s / t_dyn * Hot with f_s = 0.595776990
 * at z = 1.5 and 0 at z = 1. The rates of the CGM are compared with those of the CGM alone. */
int test_state_at_full_suppression(void) {
  static const double TO_MSUN_PER_YR = 0.010224650644266;
  configure_with_cooling();
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");

  for (int i = 0; i < 400; i++) {
    const double hot = 1.0e-3 * pow(10.0, i * 0.0125); /* 1e-3 to 1e2 */
    const double redshift = i % 2 == 0 ? 1.0 : 1.5;
    const double streams = i % 2 == 0 ? 0.0 : 595.7769898885 * hot * TO_MSUN_PER_YR;
    struct ModuleContext ctx = {.redshift = redshift, .params = &MimicConfig};
    struct GalaxyData galaxies[3] = {{0}};
    galaxies[0].HotGas = galaxies[1].HotGas = hot;
    galaxies[1].CGMgas = galaxies[2].CGMgas = 3.0;
    for (int k = 0; k < 3; k++) {
      struct GalaxyData *galaxy = &galaxies[k];
      galaxy->MetalsHotGas = 0.01 * galaxy->HotGas;
      galaxy->BlackHoleMass = 1.0;
      galaxy->CoolingRate = galaxy->mdot_cool = galaxy->mdot_stream = 77.0f;
      struct Halo halo = {
          .Mvir = 100.0, .Rvir = 0.17, .Vvir = 170.0, .dT = 0.001, .galaxy = galaxy};
      TEST_ASSERT(sage26rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");
      TEST_ASSERT(galaxy->mdot_cool == 0.0f, "no hot gas cools by radiation");
      const double wanted = k < 2 ? streams : 0.0;
      TEST_ASSERT(fabs(galaxy->mdot_stream - wanted) <= 1e-6 * wanted, "the streams flow");
    }
    /* mdot_stream is in Msun/yr and CoolingRate in Msun/Gyr */
    TEST_ASSERT(fabs(galaxies[0].CoolingRate - 1e9 * galaxies[0].mdot_stream) <=
                    1e-6 * galaxies[0].CoolingRate,
                "hot gas alone: the streams are the whole flux");
    TEST_ASSERT(galaxies[2].CoolingRate > 0.0f, "the CGM cools");
    const double sum = (double)galaxies[0].CoolingRate + galaxies[2].CoolingRate;
    TEST_ASSERT(fabs(galaxies[1].CoolingRate - sum) <= 1e-6 * sum,
                "hot gas and CGM: the streams, and the CGM as if alone");
  }
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* A halo of 100 has no cold streams at z = 1, f_s = 0.595776990 at z = 1.5 and only streams at
 * z = 15. An internal flux of 1 is 1e10 * 3.155e16 / 3.08568e19 Msun/Gyr. */
int test_parts_of_the_flux(void) {
  static const double TO_MSUN_PER_YR = 0.010224650644266;
  static const double redshifts[] = {1.0, 1.5, 15.0};
  static const double fractions[] = {0.0, 0.5957769898885, 1.0};
  static const double contents[] = {1.0e-3, 0.7, 60.0};
  static const double black_holes[] = {0.0, 1.0e-7, 1.0e-6, 1.0};
  static const double remembered[] = {0.0, 0.004, 1.0};
  int held_by_streams = 0;
  configure_with_cooling();
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  for (int n = 0; n < 3 * 3 * 4 * 3; n++) {
    const double redshift = redshifts[n % 3], f_s = fractions[n % 3];
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = contents[(n / 3) % 3];
    galaxy.MetalsHotGas = 0.01 * galaxy.HotGas;
    galaxy.BlackHoleMass = black_holes[(n / 9) % 4];
    galaxy.Rheat = remembered[n / 36];
    struct Halo halo = {.Mvir = 100.0, .Rvir = 0.17, .Vvir = 170.0, .dT = 0.001, .galaxy = &galaxy};
    const struct RateContext rate_ctx = {.redshift = redshift, .params = &MimicConfig};
    struct ModuleContext ctx = {.redshift = redshift, .params = &MimicConfig};

    double c[SAGE26RATE_COOLING_NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_cooling_rates(&rate_ctx, &halo, c) == 0, "the law should succeed");
    const struct HotGasLaw law = sage26rate_cooling_hot_gas_law(&halo, redshift, &MimicConfig);
    const double flux = c[SAGE26RATE_COOLING_TRANSFER_HOT_COOLING] * galaxy.HotGas;
    const double streams = law.streams * galaxy.HotGas, radiative = law.radiative * galaxy.HotGas;
    TEST_ASSERT(fabs(streams + radiative - flux) <= 1e-12 * flux,
                "the two parts should sum to the flux of the hot gas");
    TEST_ASSERT(fabs(law.streams - 1000.0 * f_s) <= 1e-12 * 1000.0 * f_s,
                "the streams should be f_s / t_dyn, whatever the heating");
    TEST_ASSERT(f_s < 1.0 || radiative == 0.0, "with only streams nothing else cools");

    TEST_ASSERT(sage26rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");
    const double wanted_stream = streams * TO_MSUN_PER_YR, wanted_cool = radiative * TO_MSUN_PER_YR;
    TEST_ASSERT(fabs(galaxy.mdot_stream - wanted_stream) <= 1e-6 * wanted_stream, "mdot_stream");
    TEST_ASSERT(fabs(galaxy.mdot_cool - wanted_cool) <= 1e-6 * wanted_cool, "mdot_cool");
    if (galaxy.Rheat == 1.0 || galaxy.BlackHoleMass == 1.0) {
      TEST_ASSERT(galaxy.mdot_cool == 0.0f, "past or present heating should stop the rest");
      held_by_streams += streams > 0.0;
    }
  }
  TEST_ASSERT(held_by_streams > 0, "streams should flow through full heating somewhere");
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

int test_state_without_the_cooling_law(void) {
  configure();
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct ModuleContext ctx = {.redshift = 1.5, .params = &MimicConfig};
  struct GalaxyData galaxy = {0};
  galaxy.HotGas = galaxy.CGMgas = 1.0;
  struct Halo halo = {.Mvir = 100.0, .Rvir = 0.17, .Vvir = 170.0, .dT = 0.001, .galaxy = &galaxy};
  TEST_ASSERT(sage26rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");
  TEST_ASSERT(galaxy.CoolingRate == 0.0f && galaxy.mdot_cool == 0.0f && galaxy.mdot_stream == 0.0f,
              "no gas cools");
  TEST_ASSERT(galaxy.tcool == 0.0f && galaxy.tff == -1.0f && galaxy.RcoolToRvir == -1.0f,
              "no reservoir is described");
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/** The star formation law in the rate phase, with the run files' parameters */
static void configure_with_star_formation(void) {
  configure();
  sage26rate_test_load_run_file_parameters(NULL, 0);
  test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
}

/* The loading is min(2.9 * (1 + z)^1.25 * v, 2 * 251382.604 / Vvir^2), with v = (Vvir / 60)^-3.2
 * below 60 km/s, 60 / Vvir above it, and the velocity not taken below 1 km/s in v. The hydrogen is
 * that of h = 0.73: f_ion is 0.1218634713 for ColdGas 1 at 1/128 Mpc/h, and 1 below 0.5 Msun/pc^2
 * at the centre. */
int test_cold_gas_state(void) {
  static const struct {
    const char *name;
    double vvir, redshift, cold, stars, r_d;
    double loading, h2, h1;
  } rows[] = {
      {"above 60 km/s", 100.0, 0.0, 1.0, 2.0, 0.0078125, 1.74, 0.026273876491782, 0.62674898054779},
      {"at redshift 2", 100.0, 2.0, 1.0, 2.0, 0.0078125, 6.8699063476120, 0.026273876491782,
       0.62674898054779},
      {"below 60 km/s", 40.0, 3.0, 0.25, 1.0, 0.00390625, 60.043363989730, 0.011016664934801,
       0.15278112190770},
      {"at the energy ceiling", 200.0, 9.0, 5.0, 0.0, 0.0009765625, 12.569130216189,
       1.9067098737758, 1.7917581029326},
      {"a disc wholly ionised", 100.0, 0.0, 0.001, 0.0, 0.0078125, 1.74, 4.9311840950614e-9, 0.0},
      {"no cold gas, so no stars form", 100.0, 0.0, 0.0, 2.0, 0.0078125, 1.74, 0.0, 0.0},
      /* Without a radius nothing is ionised either: 0.74 * 1 */
      {"no disc radius, so no stars form", 100.0, 0.0, 1.0, 2.0, 0.0, 1.74, 0.0, 0.74},
      {"no Vvir, so no stars form", 0.0, 0.0, 1.0, 2.0, 0.0078125, 0.0, 0.026273876491782,
       0.62674898054779},
  };
  for (int with_law = 1; with_law >= 0; with_law--) {
    if (with_law) {
      configure_with_star_formation();
    } else {
      configure();
    }
    TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
    for (size_t i = 0; i < 2 * sizeof(rows) / sizeof(rows[0]); i++) {
      const size_t k = i / 2;
      struct GalaxyData galaxy = {0};
      galaxy.FFBRegime = (int)(i % 2);
      galaxy.ColdGas = rows[k].cold;
      galaxy.StellarMass = rows[k].stars;
      galaxy.DiskScaleRadius = rows[k].r_d;
      /* Values left by an earlier snapshot */
      galaxy.MassLoading = galaxy.H2gas = galaxy.H1gas = 77.0f;
      struct Halo halo = {.Vvir = rows[k].vvir, .Rvir = 0.1, .dT = 0.001, .galaxy = &galaxy};
      struct ModuleContext ctx = {.redshift = rows[k].redshift, .params = &MimicConfig};
      TEST_ASSERT(sage26rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");

      char name[128];
      snprintf(name, sizeof(name), "%s, FFBRegime %d%s", rows[k].name, galaxy.FFBRegime,
               with_law ? "" : ", without the law");
      /* In a burst at most FFBMaxMassLoading, 4 */
      const double eta = galaxy.FFBRegime == 1 ? fmin(rows[k].loading, 4.0) : rows[k].loading;
      const double loading = with_law ? eta : 0.0;
      /* The outputs are floats */
      CASE_ASSERT(fabs(galaxy.MassLoading - loading) <= 1e-7 * loading, name, "MassLoading");
      CASE_ASSERT(fabs(galaxy.H2gas - rows[k].h2) <= 1e-7 * rows[k].h2, name, "H2gas");
      CASE_ASSERT(fabs(galaxy.H1gas - rows[k].h1) <= 1e-7 * rows[k].h1, name, "H1gas");
      CASE_ASSERT(galaxy.ColdGas == rows[k].cold, name, "recording moves no gas");
    }
    module_system_cleanup();
    check_memory_leaks();
  }
  return TEST_PASS;
}

/* A feedback-free burst is linear in the cold gas: in a galaxy of 100 km/s with a disc of 1/128
 * Mpc/h stars form at 0.2 * 100 * 128 / 3 = 853.333 of it per unit time and k = (0.57 + 1.74) *
 * 853.333 = 1971.2 drains it. Over dT = 0.0015, from 2 units of gas,
 *
 *     locked   = 0.57 * 853.333 * 2 * (1 - exp(-2.9568)) / 1971.2 = 0.4678515568111
 *     formed   = locked / 0.57 = 0.8207922049318,   over dT: 547.1948032879
 *     reheated = 1.74 * formed = 1.428178436581,    over dT: 952.1189577209 */
int test_star_formation_of_a_disc(void) {
  configure_with_star_formation();
  /* Tight enough that the scheme's error is below the rounding of the outputs, which are floats */
  MimicConfig.RateIntegration.relative_tolerance = 1e-10;
  MimicConfig.RateIntegration.absolute_tolerance = 1e-13;
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, 1, 3);
  struct Halo *halo = &group.ws.halos[0];
  struct GalaxyData *g = halo->galaxy;
  halo->dT = 0.0015;
  halo->Vvir = 100.0;
  halo->Rvir = 0.1;
  g->Regime = 1;
  g->FFBRegime = 1;
  g->DiskScaleRadius = 0.0078125f;
  g->ColdGas = 2.0;
  rate_group_run_snapshot(&group);
  printf("  StarFormationRate off by %.1e, SupernovaOutflowRate by %.1e, the locked mass by %.1e\n",
         g->StarFormationRate / 547.1948032879 - 1.0,
         g->SupernovaOutflowRate / 952.1189577209 - 1.0, g->StellarMass / 0.4678515568111 - 1.0);
  const double tolerance = 1e-6;
  TEST_ASSERT(fabs(g->StarFormationRate - 547.1948032879) <= tolerance * 547.1948032879,
              "StarFormationRate is the locked mass over (1 - R) dT");
  TEST_ASSERT(fabs(g->SupernovaOutflowRate - 952.1189577209) <= tolerance * 952.1189577209,
              "SupernovaOutflowRate is the reheated mass over dT");
  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

/* A central and a satellite with intervals of their own. Their cold gas is lost only to the stars
 * and by reheating, so what the stars did not lock was reheated. */
int test_rates_count_each_event_once(void) {
  enum { ROWS = 2, SUBSTEPS = 3 };
  static const double intervals[ROWS] = {0.0004, 0.0006};
  static const struct {
    const char *name;
    int disc, burst;
  } cases[] = {{"star formation in the disc", 1, 0}, {"bursts", 0, 1}, {"both", 1, 1}};

  for (int k = 0; k < 3; k++) {
    configure();
    sage26rate_test_load_run_file_parameters(NULL, 0);
    MimicConfig.Snaplistlen = 6; /* at redshift 0 throughout */
    if (cases[k].disc) {
      test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
    }
    if (cases[k].burst) {
      test_phase_add("galaxy_physics", "sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
      test_phase_add("galaxy_physics", "sage26rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY);
    }
    FILE *capture = tmpfile(); /* the modules warn of the partners this pipeline leaves out */
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    fclose(capture);
    CASE_ASSERT(rc == 0, cases[k].name, "start-up should succeed");

    struct RateGroup group;
    rate_group_create(&group, ROWS, SUBSTEPS);
    double cold[ROWS], stars[ROWS];
    for (int i = 0; i < ROWS; i++) {
      struct Halo *h = &group.ws.halos[i];
      h->dT = intervals[i];
      h->Mvir = 100.0;
      h->Vvir = 200.0;
      h->Rvir = 0.2;
      h->Vmax = 100.0f;
      h->galaxy->Regime = i;
      h->galaxy->DiskScaleRadius = 0.0078125f;
      h->galaxy->ColdGas = cold[i] = 10.0 - i;
      h->galaxy->StellarMass = stars[i] = 1.0;
    }
    rate_group_run_snapshot(&group);

    for (int i = 0; i < ROWS; i++) {
      const struct GalaxyData *g = group.ws.halos[i].galaxy;
      const double locked = g->StellarMass - stars[i];
      const double reheated = cold[i] - g->ColdGas - locked;
      printf("  %s, row %d: %.6f into stars, %.6f of it in the disc; %.6f reheated, %.6f by it\n",
             cases[k].name, i, locked, g->DiscStarsFormed, reheated, g->ReheatedGas);
      CASE_ASSERT(locked > 0.0 && reheated > 0.0, cases[k].name, "stars form and reheat gas");
      CASE_ASSERT((g->DiscStarsFormed > 0.0) == cases[k].disc &&
                      (locked - g->DiscStarsFormed > 1e-3 * locked) == cases[k].burst &&
                      (reheated - g->ReheatedGas > 1e-3 * reheated) == cases[k].burst,
                  cases[k].name, "the disc and the burst both take part where they should");
      const double sfr = locked / 0.57 / intervals[i], outflow = reheated / intervals[i];
      CASE_ASSERT(fabs(g->StarFormationRate - sfr) <= 1e-6 * sfr, cases[k].name,
                  "StarFormationRate is all the stars formed over dT");
      CASE_ASSERT(fabs(g->SupernovaOutflowRate - outflow) <= 1e-6 * outflow, cases[k].name,
                  "SupernovaOutflowRate is all the reheated mass over dT");
    }
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_placement(void) {
  static const struct {
    const char *name;
    int pre, substep, post;
    int accepted;
  } rows[] = {{"once in post_timestep", 0, 0, 1, 1},  {"nowhere", 0, 0, 0, 0},
              {"in pre_timestep", 1, 0, 0, 0},        {"in a substep phase", 0, 1, 0, 0},
              {"twice in post_timestep", 0, 0, 2, 0}, {"in a substep phase too", 0, 1, 1, 0},
              {"in pre_timestep too", 1, 0, 1, 0}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    rate_pipeline_reset();
    sage26rate_test_append_model_parameter("RecycleFraction", "0.43");
    for (int k = 0; k < rows[i].pre; k++) {
      test_pre_timestep_add(RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
    }
    for (int k = 0; k < rows[i].substep; k++) {
      test_phase_add("galaxy_physics", RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
    }
    for (int k = 0; k < rows[i].post; k++) {
      test_post_timestep_add(RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
    }
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = sage26rate_record_rates_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    TEST_ASSERT((rc == 0) == (rows[i].accepted != 0), rows[i].name);
    TEST_ASSERT(rows[i].accepted || strstr(log, "exactly once, in post_timestep") != NULL,
                "the message should say where the module belongs");
    test_free_pre_timestep();
    test_free_substep_phases();
    test_free_post_timestep();
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_recycle_fraction(void) {
  rate_pipeline_reset();
  sage26rate_test_append_model_parameter("RecycleFraction", "1");
  test_post_timestep_add(RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
  FILE *capture = tmpfile();
  TEST_ASSERT(capture != NULL, "a temporary file should open");
  FILE *old_out = set_log_output(capture);
  const int rc = sage26rate_record_rates_init();
  set_log_output(old_out);
  const char *log = read_captured_log(capture);
  fclose(capture);
  TEST_ASSERT(rc != 0 && strstr(log, "RecycleFraction") != NULL,
              "start-up should refuse a RecycleFraction of 1 and name it");
  test_free_post_timestep();
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Output Rates and End-of-Interval Values\n");
  printf("============================================================\n");

  TEST_RUN(test_formulas);
  TEST_RUN(test_rates_of_an_integrated_snapshot);
  TEST_RUN(test_state_at_the_end);
  TEST_RUN(test_state_at_full_suppression);
  TEST_RUN(test_parts_of_the_flux);
  TEST_RUN(test_state_without_the_cooling_law);
  TEST_RUN(test_cold_gas_state);
  TEST_RUN(test_star_formation_of_a_disc);
  TEST_RUN(test_rates_count_each_event_once);
  TEST_RUN(test_placement);
  TEST_RUN(test_recycle_fraction);

  TEST_SUMMARY();

  return TEST_RESULT();
}
