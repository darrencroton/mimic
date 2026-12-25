/**
 * @file    test_mpi_sham_population.c
 * @brief   The completeness floor found on several MPI tasks (shared/sham_population.h)
 *
 * The unit runner compiles without -DMPI, so test_unit_sham_population.c sees one task only.
 * tests/manual/test_distributed_identity.py (make tests-distributed) compiles this file with
 * `mpicc -DMPI` in the sham build's generated code and runs it under `$MPIRUN -np 3`.
 *
 * A bin of ShamVpeak counts only with SHAM_VPEAK_BIN_MIN_ROWS rows over all tasks. Here each of
 * three tasks holds 40 rows in each of three bins, so no task alone has a bin that counts, and the
 * floor can be found only from the sums. The rows at 200 and 100 km/s are complete
 * and those at 50 km/s are not, which puts the floor at 100 km/s.
 */

#include <mpi.h>
#include <stdlib.h>

#include "framework/test_framework.h"
#include "memory.h"

#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_population.h"

#define CONTROL_TASKS 3
#define ROWS_PER_GROUP 40
#define MIN_PARTICLES 20
#define MAX_ROWS (3 * ROWS_PER_GROUP)

/** Test stub: no module callback is running (a direct call outside any dispatch). */
enum RunningCallbackKind module_registry_running_callback(const char **module_name) {
  if (module_name != NULL) {
    *module_name = NULL;
  }
  return RUNNING_CALLBACK_NONE;
}

/** Test stub: main.c is not linked; a FATAL_ERROR in the linked sources ends every task. */
void myexit(int signum) {
  MPI_Abort(MPI_COMM_WORLD, signum != 0 ? signum : 1);
  exit(signum != 0 ? signum : 1);
}

/**
 * @brief   Every task has the floor and totals of all tasks' rows, and its own rows above that
 * floor
 */
static int test_floor_found_over_tasks(void) {
  static const float vpeak[] = {200.0f, 100.0f, 50.0f};
  static struct Halo halos[MAX_ROWS];
  static struct GalaxyData galaxies[MAX_ROWS];
  int64_t num_rows = 0;
  for (int g = 0; g < 3; g++) {
    for (int i = 0; i < ROWS_PER_GROUP; i++, num_rows++) {
      sham_test_row(&halos[num_rows], &galaxies[num_rows], 0,
                    num_rows * CONTROL_TASKS + ThisTask + 1, vpeak[g]);
      galaxies[num_rows].ShamNpeak = (vpeak[g] >= 100.0f) ? MIN_PARTICLES : MIN_PARTICLES - 1;
    }
  }
  const struct SnapshotContext ctx = sham_test_context(5);
  const struct ShamFloorRule rule = {
      .fixed = false, .completeness_fraction = 0.9, .min_particles = MIN_PARTICLES};
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  const int rc = sham_select_catalogue(&ctx, halos, num_rows, &rule, &catalogue, &selection);

  /* every task reaches the reduction whatever it found, so that none is left waiting in it */
  int ok =
      rc == 0 && selection.has_floor && selection.floor == sham_vpeak_bin_edge(100) &&
      selection.num_rows == 9 * ROWS_PER_GROUP && selection.num_catalogue == 6 * ROWS_PER_GROUP &&
      selection.bin_rows[84] == 3 * ROWS_PER_GROUP && selection.bin_complete[84] == 0 &&
      selection.bin_complete[100] == 3 * ROWS_PER_GROUP && catalogue.count == 2 * ROWS_PER_GROUP;
  int all_ok = 0;
  MPI_Allreduce(&ok, &all_ok, 1, MPI_INT, MPI_LAND, MPI_COMM_WORLD);
  sham_population_free(&catalogue);
  TEST_ASSERT(all_ok, "every task has the floor and the totals of all tasks' rows");
  return TEST_PASS;
}

int main(int argc, char **argv) {
  MPI_Init(&argc, &argv);
  MPI_Comm_rank(MPI_COMM_WORLD, &ThisTask);
  MPI_Comm_size(MPI_COMM_WORLD, &NTask);
  if (ThisTask != 0 && freopen("/dev/null", "w", stdout) == NULL) {
    MPI_Abort(MPI_COMM_WORLD, 2);
  }
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  if (NTask != CONTROL_TASKS) {
    TEST_MARKER_FAIL("test_mpi_sham_population", "must run at -np 3");
    MPI_Finalize();
    return 1;
  }
  TEST_RUN(test_floor_found_over_tasks);

  TEST_SUMMARY();
  const int result = TEST_RESULT();
  MPI_Finalize();
  return result;
}
