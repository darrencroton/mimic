/**
 * @file    test_unit_sage26rate_event_conservation.c
 * @brief   The events of the package conserve the baryons and the metals of a group
 *
 * A group of a central and one satellite, both holding all seven reservoirs with metals and a
 * black hole, goes through one event at a time, by the modules' own process() functions in the
 * order the run files give them. The sum of the seven reservoirs over the active rows must be the
 * same before and after, and so must the sum of the six metal tracers once two known amounts are
 * allowed for: the black hole takes metals out at the metallicity of the host's cold gas, and the
 * stars formed add their yield. Both hold to 1e-12 relative.
 *
 * No yield reaches the cold gas before the last growth of an event's black hole, and no removal
 * changes a metallicity, so every growth is at the metallicity the host's cold gas has before the
 * event (for a merger, once the satellite's cold gas has joined it). The stars formed are the
 * growth of the group's stellar mass over 1 - RecycleFraction.
 *
 * Every galaxy that survives an event keeps its own heating radius Rheat, to the last bit: the one
 * of a satellite consumed in a merger or a disruption, the larger here, is lost with it.
 *
 * Test cases, each for a central of Regime 0 and 1 (the satellite holding the other), and those
 * that grow a black hole also with a wind too weak and one strong enough to eject the cold gas:
 *   - test_merger: a minor merger, whose burst rechecks the instability of the target's disk, and
 *     a major one
 *   - test_disruption: the satellite disrupted to the central's ICS
 *   - test_disk_instability: the instability with its black-hole growth and burst, on the central
 *     and on the satellite
 *   - test_ram_pressure_stripping: the satellite's cold gas partly stripped
 *   - test_burst: the burst alone, on the central and on the satellite
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/event_contracts.h"
#include "modules/sage26rate_resolve_mergers_and_disruption/sage_merger_ops.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26rate_resolve_mergers_and_disruption_init(void);
extern int sage26rate_resolve_mergers_and_disruption_cleanup(void);
extern int sage26rate_quasar_mode_init(void);
extern int sage26rate_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage26rate_quasar_mode_cleanup(void);
extern int sage26rate_starburst_feedback_init(void);
extern int sage26rate_starburst_feedback_process(struct ModuleContext *ctx, struct Halo *halos,
                                                 int ngal);
extern int sage26rate_starburst_feedback_cleanup(void);
extern int sage26rate_disk_instability_init(void);
extern int sage26rate_disk_instability_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal);
extern int sage26rate_disk_instability_cleanup(void);
extern int sage26rate_ram_pressure_stripping_init(void);
extern int sage26rate_ram_pressure_stripping_process(struct ModuleContext *ctx, struct Halo *halos,
                                                     int ngal);
extern int sage26rate_ram_pressure_stripping_cleanup(void);

#define TEST_SNAPSHOT (MIMIC_SNAPSHOT_ARRAY_LENGTH - 1)
#define RECYCLE_FRACTION 0.43
#define YIELD 0.025

/** Heating radii of the central and the satellite [Mpc/h] */
static const double HEATING_RADII[] = {0.013, 0.029};

/* QuasarModeEfficiency values: a wind that ejects nothing, and one that ejects the cold gas */
static const char *const WIND_EFFICIENCIES[] = {"0.0", "1.0"};
#define NUM_WINDS 2

/** @brief The group and the context the modules receive */
struct Group {
  struct Halo halos[2];
  struct GalaxyData galaxies[2];
  struct ModuleContext ctx;
};

/** @brief Configure the four event modules and the resolver as the run files do */
static int init_modules(const char *quasar_mode_efficiency) {
  init_memory_system(0);
  reset_config();
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  MimicConfig.UnitMass_in_g = 1.989e43;
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.G = 43.0071;
  MimicConfig.BoxSize = 62.5;
  MimicConfig.Snaplistlen = MIMIC_SNAPSHOT_ARRAY_LENGTH;
  MimicConfig.AA[TEST_SNAPSHOT] = 0.5;

  const char *const overrides[][2] = {
      {"QuasarModeEfficiency", quasar_mode_efficiency},
      {"FracZleaveDisk", "0.3"},
  };
  sage26rate_test_load_run_file_parameters(overrides, 2);

  test_pre_timestep_add("sage26rate_initialise_merger_clock", PROCESSING_MODE_FULL_HALO);
  test_pre_timestep_add("sage26rate_set_disk_scale_radius", PROCESSING_MODE_FULL_HALO);
  test_phase_add("galaxy_physics", "sage26rate_ram_pressure_stripping", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26rate_quasar_mode", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("satellite_mergers", "sage26rate_resolve_mergers_and_disruption",
                 PROCESSING_MODE_FULL_HALO);
  test_phase_add("satellite_mergers", "sage26rate_quasar_mode", PROCESSING_MODE_PER_EVENT);
  test_phase_add("satellite_mergers", "sage26rate_starburst_feedback", PROCESSING_MODE_PER_EVENT);

  return sage26rate_ram_pressure_stripping_init() != 0 || sage26rate_disk_instability_init() != 0 ||
         sage26rate_quasar_mode_init() != 0 || sage26rate_starburst_feedback_init() != 0 ||
         sage26rate_resolve_mergers_and_disruption_init() != 0;
}

static void cleanup_modules(void) {
  sage26rate_resolve_mergers_and_disruption_cleanup();
  sage26rate_starburst_feedback_cleanup();
  sage26rate_quasar_mode_cleanup();
  sage26rate_disk_instability_cleanup();
  sage26rate_ram_pressure_stripping_cleanup();
  test_free_pre_timestep();
  test_free_substep_phases();
  check_memory_leaks();
}

/**
 * @brief Fill one galaxy: `scale` times one set of reservoirs, each with its own metallicity
 *
 * Half of its stars are in the bulge, and its disk is unstable for the Vmax and disk radius the
 * halos carry.
 */
static void fill_galaxy(struct GalaxyData *g, const double scale, const int regime) {
  memset(g, 0, sizeof(*g));
  g->HotGas = 7.3 * scale;
  g->MetalsHotGas = 0.041 * scale;
  g->CGMgas = 3.1 * scale;
  g->MetalsCGMgas = 0.017 * scale;
  g->ColdGas = 2.7 * scale;
  g->MetalsColdGas = 0.037 * scale;
  g->EjectedGas = 1.9 * scale;
  g->MetalsEjectedGas = 0.013 * scale;
  g->StellarMass = 4.6 * scale;
  g->MetalsStellarMass = 0.033 * scale;
  g->BulgeMass = 2.3 * scale;
  g->MetalsBulgeMass = 0.011 * scale;
  g->MergerBulgeMass = (float)g->BulgeMass;
  g->BlackHoleMass = 0.0031 * scale;
  g->ICS = 0.7 * scale;
  g->MetalsICS = 0.007 * scale;
  g->DiskScaleRadius = 0.004f;
  g->RamPressureRadius = -1.0f;
  g->Regime = regime;
}

/** @brief A central of the given Regime and a satellite of `scale` times its content */
static void build_group(struct Group *group, const int central_regime, const double scale) {
  memset(group, 0, sizeof(*group));
  fill_galaxy(&group->galaxies[0], 1.0, central_regime);
  fill_galaxy(&group->galaxies[1], scale, 1 - central_regime);
  for (int i = 0; i < 2; i++) {
    struct Halo *halo = &group->halos[i];
    halo->Type = i;
    halo->CentralHalo = 0;
    halo->SnapNum = TEST_SNAPSHOT - 1;
    halo->dT = 0.01;
    halo->Mvir = i == 0 ? 100.0 : 0.0;
    halo->Rvir = 0.5;
    halo->Vvir = 200.0;
    halo->Vmax = 60.0;
    halo->galaxy = &group->galaxies[i];
    halo->galaxy->Rheat = HEATING_RADII[i];
  }
  const float offset[3] = {0.375f, 0.5f, 0.0f};
  const float velocity[3] = {600.0f, 800.0f, 0.0f};
  for (int k = 0; k < 3; k++) {
    group->halos[1].Pos[k] = offset[k];
    group->halos[1].Vel[k] = velocity[k];
  }
  group->ctx.snapshot_number = TEST_SNAPSHOT;
  group->ctx.num_substeps = 1;
  group->ctx.time = 1.0;
  group->ctx.params = &MimicConfig;
  group->ctx.central_galaxy = &group->halos[0];
}

/** @brief The phase's merger-event consumers, in their run-file order */
static int run_merger_consumers(struct ModuleContext *ctx, struct Halo *halos, int source_idx,
                                int target_idx, double mass_ratio, double source_dt) {
  const struct ModuleEvent event = {
      .producer_module_id = MODULE_ID_SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION,
      .event_id = SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
      .source_index = source_idx,
      .target_index = target_idx,
      .value0 = mass_ratio,
      .value1 = source_dt};
  ctx->active_event = &event;
  const int status = sage26rate_quasar_mode_process(ctx, &halos[target_idx], 1) != 0 ||
                     sage26rate_starburst_feedback_process(ctx, &halos[target_idx], 1) != 0;
  ctx->active_event = NULL;
  return status ? -1 : 0;
}

/** @brief The group's sums before an event */
struct Sums {
  double baryons, metals, stars, black_holes;
};

static struct Sums sum_group(const struct Group *group) {
  struct Sums s = {group_baryons(group->halos, 2), group_metals(group->halos, 2), 0.0, 0.0};
  for (int i = 0; i < 2; i++) {
    if (group->halos[i].Type != 3) {
      s.stars += group->galaxies[i].StellarMass;
      s.black_holes += group->galaxies[i].BlackHoleMass;
    }
  }
  return s;
}

/**
 * @brief Compare the group after an event with its sums before
 *
 * @param growth_metallicity  Metallicity of the host's cold gas while its black hole grew
 * @param stars_formed        Gross mass of the stars the event formed
 */
static int check_conserved(const struct Group *group, const struct Sums *before,
                           const double growth_metallicity, const double stars_formed,
                           const char *name) {
  const struct Sums after = sum_group(group);
  const double accreted = after.black_holes - before->black_holes;
  CASE_ASSERT(conserved(after.baryons, before->baryons), name, "the baryons are conserved");
  CASE_ASSERT(conserved(after.metals,
                        before->metals - growth_metallicity * accreted + YIELD * stars_formed),
              name, "the metals change by the yield less what the black hole took");
  for (int i = 0; i < 2; i++) {
    CASE_ASSERT(group->halos[i].Type == 3 || tracers_within_parents(&group->galaxies[i]), name,
                "no tracer is above its parent");
    CASE_ASSERT(group->halos[i].Type == 3 || group->galaxies[i].Rheat == HEATING_RADII[i], name,
                "a surviving galaxy keeps its own heating radius");
  }
  return TEST_PASS;
}

static double stars_formed_since(const struct Group *group, const struct Sums *before) {
  return (sum_group(group).stars - before->stars) / (1.0 - RECYCLE_FRACTION);
}

/** @test The merger with its black-hole growth, burst and, when minor, instability recheck */
static int test_merger(void) {
  /* The satellite's content over the target's: mass ratios below and above the threshold, 0.3 */
  const double scales[] = {0.2, 0.8};
  for (int w = 0; w < NUM_WINDS; w++) {
    TEST_ASSERT(init_modules(WIND_EFFICIENCIES[w]) == 0, "the modules initialise");
    for (int regime = 0; regime < 2; regime++) {
      for (int k = 0; k < 2; k++) {
        char name[96];
        snprintf(name, sizeof(name), "%s merger, central Regime %d, quasar efficiency %s",
                 k == 0 ? "minor" : "major", regime, WIND_EFFICIENCIES[w]);
        struct Group group;
        build_group(&group, regime, scales[k]);
        const struct GalaxyData *target = &group.galaxies[0];
        const double metallicity = (target->MetalsColdGas + group.galaxies[1].MetalsColdGas) /
                                   (target->ColdGas + group.galaxies[1].ColdGas);
        const struct Sums before = sum_group(&group);

        CASE_ASSERT(sage26rate_resolve_mergers_and_disruption_pass(&group.ctx, group.halos, 2,
                                                                   run_merger_consumers, NULL) == 0,
                    name, "the pass runs");
        CASE_ASSERT(group.halos[1].Type == 3, name, "the satellite merges");
        const double stars = stars_formed_since(&group, &before);
        CASE_ASSERT(sum_group(&group).black_holes > before.black_holes, name,
                    "the black hole grows");
        CASE_ASSERT(w == 0 ? stars > 0.1 : target->ColdGas == 0.0, name,
                    "the burst forms stars, or the wind has taken its gas");
        /* Only the recheck of a minor merger's burst puts new stars in the instability bulge of a
         * target whose disk is not dominant */
        CASE_ASSERT(w == 1 || k == 1 || target->InstabilityBulgeMass > 0.0f, name,
                    "the minor merger's burst rechecks the disk");
        if (check_conserved(&group, &before, metallicity, stars, name) != TEST_PASS) {
          return TEST_FAIL;
        }
      }
    }
    cleanup_modules();
  }
  return TEST_PASS;
}

/** @test The disrupted satellite's gas, stars, ICS and black hole all reach the central */
static int test_disruption(void) {
  TEST_ASSERT(init_modules(WIND_EFFICIENCIES[0]) == 0, "the modules initialise");
  for (int regime = 0; regime < 2; regime++) {
    char name[64];
    snprintf(name, sizeof(name), "disruption, central Regime %d", regime);
    struct Group group;
    build_group(&group, regime, 0.2);
    group.galaxies[1].MergTime = 1.0f;
    const struct Sums before = sum_group(&group);
    CASE_ASSERT(sage26rate_resolve_mergers_and_disruption_pass(&group.ctx, group.halos, 2,
                                                               run_merger_consumers, NULL) == 0,
                name, "the pass runs");
    CASE_ASSERT(group.halos[1].Type == 3 && group.galaxies[0].ICS_disrupt > 0.0f, name,
                "the satellite is disrupted");
    CASE_ASSERT(group.galaxies[0].BlackHoleMass > 0.0031, name,
                "its black hole joins the central's");
    /* The stars move to the ICS, and none form */
    if (check_conserved(&group, &before, 0.0, 0.0, name) != TEST_PASS) {
      return TEST_FAIL;
    }
  }
  cleanup_modules();
  return TEST_PASS;
}

/** @test The instability's stellar transfer, black-hole growth and burst on either galaxy */
static int test_disk_instability(void) {
  for (int w = 0; w < NUM_WINDS; w++) {
    TEST_ASSERT(init_modules(WIND_EFFICIENCIES[w]) == 0, "the modules initialise");
    for (int regime = 0; regime < 2; regime++) {
      for (int host = 0; host < 2; host++) {
        char name[96];
        snprintf(name, sizeof(name), "instability of the %s, central Regime %d, efficiency %s",
                 host == 0 ? "central" : "satellite", regime, WIND_EFFICIENCIES[w]);
        struct Group group;
        build_group(&group, regime, 0.5);
        const struct GalaxyData *g = &group.galaxies[host];
        const double metallicity = g->MetalsColdGas / g->ColdGas;
        const struct Sums before = sum_group(&group);
        struct Halo *row = &group.halos[host];
        CASE_ASSERT(sage26rate_disk_instability_process(&group.ctx, row, 1) == 0 &&
                        sage26rate_quasar_mode_process(&group.ctx, row, 1) == 0 &&
                        sage26rate_starburst_feedback_process(&group.ctx, row, 1) == 0,
                    name, "the modules run");
        const double stars = stars_formed_since(&group, &before);
        CASE_ASSERT(g->UnstableDiskGasFraction > 0.0 && g->InstabilityBulgeMass > 0.0f, name,
                    "the disk is unstable");
        CASE_ASSERT(w == 0 ? stars > 0.1 : g->ColdGas == 0.0, name,
                    "the burst forms stars, or the wind has taken its gas");
        if (check_conserved(&group, &before, metallicity, stars, name) != TEST_PASS) {
          return TEST_FAIL;
        }
      }
    }
    cleanup_modules();
  }
  return TEST_PASS;
}

/** @test The satellite's stripped cold gas joins its own hot-phase gas */
static int test_ram_pressure_stripping(void) {
  TEST_ASSERT(init_modules(WIND_EFFICIENCIES[0]) == 0, "the modules initialise");
  for (int regime = 0; regime < 2; regime++) {
    char name[64];
    snprintf(name, sizeof(name), "ram pressure, central Regime %d", regime);
    struct Group group;
    build_group(&group, regime, 0.2);
    const double cold_before = group.galaxies[1].ColdGas;
    const struct Sums before = sum_group(&group);
    CASE_ASSERT(sage26rate_ram_pressure_stripping_process(&group.ctx, &group.halos[1], 1) == 0,
                name, "the module runs");
    CASE_ASSERT(group.galaxies[1].ColdGas < 0.99 * cold_before && group.galaxies[1].ColdGas > 0.0,
                name, "part of the cold gas is stripped");
    if (check_conserved(&group, &before, 0.0, 0.0, name) != TEST_PASS) {
      return TEST_FAIL;
    }
  }
  cleanup_modules();
  return TEST_PASS;
}

/** @test The burst alone, its feedback and yield shared between the host and the central */
static int test_burst(void) {
  TEST_ASSERT(init_modules(WIND_EFFICIENCIES[0]) == 0, "the modules initialise");
  for (int regime = 0; regime < 2; regime++) {
    for (int host = 0; host < 2; host++) {
      char name[64];
      snprintf(name, sizeof(name), "burst of the %s, central Regime %d",
               host == 0 ? "central" : "satellite", regime);
      struct Group group;
      build_group(&group, regime, 0.5);
      group.galaxies[host].UnstableDiskGasFraction = 0.4f;
      const struct Sums before = sum_group(&group);
      CASE_ASSERT(sage26rate_starburst_feedback_process(&group.ctx, &group.halos[host], 1) == 0,
                  name, "the module runs");
      const double stars = stars_formed_since(&group, &before);
      CASE_ASSERT(stars > 0.1, name, "the burst forms stars");
      if (check_conserved(&group, &before, 0.0, stars, name) != TEST_PASS) {
        return TEST_FAIL;
      }
    }
  }
  cleanup_modules();
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: Conservation in the package's events\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_merger);
  TEST_RUN(test_disruption);
  TEST_RUN(test_disk_instability);
  TEST_RUN(test_ram_pressure_stripping);
  TEST_RUN(test_burst);

  TEST_SUMMARY();
  return TEST_RESULT();
}
