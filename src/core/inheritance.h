#ifndef CORE_INHERITANCE_H
#define CORE_INHERITANCE_H

#include "types.h"

struct GalaxyPool; /* opaque; defined in galaxy_pool.c */

struct InheritanceDescendant {
  /* Driver-supplied identity, time, and descendant halo properties. halo_nr is
   * an index into the driver's input view, so it is as wide as struct
   * Halo.HaloNr. */
  int64_t halo_nr;
  int current_snap;
  double current_time;
  double new_halo_dt;
  double virial_mass;
  double virial_radius;
  double virial_velocity;
  int is_fof_central;
  long long unique_galaxy_id;
  struct HaloInitPayload halo_payload;
};

struct InheritanceProgenitorGalaxy {
  /* Source points to driver-owned processed state; inheritance deep-copies it. */
  const struct Halo *source;
  double source_time;
  int is_main_branch;
};

/**
 * @brief   Whether a descendant halo with this many progenitor rows gets a new galaxy
 *
 * The one statement of the galaxy creation rule. A halo with no progenitor row
 * gets one when it is its FoF group's central or, with model.seed_all_subhalos
 * on, whatever its place in the group; a halo with a progenitor row never does.
 *
 * progenitor_rows is the number of rows the halo's progenitors give it. The
 * drivers, which reserve workspace before inheritance runs, pass the number they
 * gathered; inherit_descendant_halos() passes the number that survived, so rows
 * it discarded (Type 3) do not count. The two differ only when a Type 3 row was
 * gathered, and the reservation is still large enough then, because the discarded
 * row leaves its place free.
 *
 * @return  1 when the rule gives a new galaxy for the number passed, 0 otherwise
 */
int descendant_gets_new_galaxy(int64_t progenitor_rows, int is_fof_central, int seed_all_subhalos);

/*
 * Build the FoF workspace rows [start, return value) for one descendant
 * subhalo. The caller owns workspace capacity, progenitor lookup, and the
 * galaxy pool `pool` that every inherited or newly created galaxy is
 * allocated from.
 *
 * Precondition: `pool` must not be NULL; every caller owns a live pool before
 * calling this function, so unlike `free_unit_halos()`, NULL is not a legal
 * "no galaxies allocated" signal here.
 *
 * Precondition: `capacity` must be large enough for every halo this call can
 * produce, i.e. capacity >= start + nprogenitors, +1 when
 * descendant_gets_new_galaxy(nprogenitors, ...) is true. The caller (the driver
 * gather step) is responsible for pre-sizing the workspace; this function only
 * asserts the bound and never grows `workspace`. Bounds are enforced with
 * assert(), so callers must satisfy the precondition rather than rely on
 * runtime growth here.
 *
 * A new galaxy is Type 0 on the FoF central and Type 1 on any other halo. On
 * either, its infall properties hold their unset value, -1: a galaxy created on a
 * satellite was never a central, so it has no infall to record.
 *
 * Workspace offsets and counts are int64_t, like the halo indices the drivers
 * compute them from; the one int consumer, struct Halo.CentralHalo, is written
 * through a checked narrowing.
 */
int64_t inherit_descendant_halos(struct GalaxyPool *pool, struct Halo *workspace, int64_t start,
                                 int64_t capacity, const struct InheritanceDescendant *descendant,
                                 const struct InheritanceProgenitorGalaxy *progenitors,
                                 int64_t nprogenitors);

/*
 * Turn a Type 0 or 1 row into a Type 2 orphan of the halo it occupies: Mvir and
 * Len become zero, deltaMvir becomes -Mvir, Rvir and Vvir are kept, and a Type 0
 * row records its Mvir, Vvir and Vmax as the infall values (a Type 1 row keeps
 * the infall values it already has). Every other field, including the galaxy
 * pointer, is left unchanged.
 *
 * Used by inheritance for a non-main-branch progenitor, and by
 * module_create_record() (module_registry.c) to initialise a created record
 * from a struct copy of its host.
 */
void make_orphan(struct Halo *halo);

#endif /* CORE_INHERITANCE_H */
