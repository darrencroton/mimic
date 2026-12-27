/**
 * @file    module_interface.h
 * @brief   Galaxy physics module interface
 *
 * This file defines the standard interface that all galaxy physics modules
 * must implement. Modules register themselves with the module registry and
 * are executed through a multi-phase pipeline with optional time sub-stepping.
 *
 * Physics-Agnostic Core (VISION.md §1): The core has zero knowledge of
 * specific physics implementations. Modules interact with core only through
 * this well-defined interface.
 *
 * Runtime Modularity (VISION.md §2): Module combinations and execution
 * structure are configurable at runtime without recompilation.
 *
 * Multi-Phase Pipeline Architecture:
 * - pre_timestep: Setup phase (once before substeps)
 * - modules.phases: Ordered user-named substep phases
 * - post_timestep: Finalization phase (once after substeps)
 * - post_snapshot: Snapshot-wide phase (horizontal driver only; once per
 *   snapshot, after every FoF group, over the whole processed population)
 *
 * Phase assignments and processing modes are specified in the input YAML configuration,
 * not in module metadata. This provides maximum flexibility - the same module
 * can be used in different phases in different configurations.
 *
 * Module Lifecycle:
 * 1. Module registers itself via module_registry_add() during program start
 * 2. Core calls init() during program initialization
 * 3. Core calls the typed callback of each family the module advertises:
 *    - process() (FoF family) for each FOF group during tree processing. May
 *      be called once per timestep or multiple times per substep, and may
 *      receive the full halo array (process_full_halo), an event target halo
 *      (process_per_event), or a single galaxy (process_by_galaxy)
 *    - process_snapshot() (snapshot family) once per snapshot from the
 *      post_snapshot phase, with a borrowed view of that snapshot's whole
 *      population; see struct Module.process_snapshot for the contract
 *    - rates() (rate family) for each active row at every law evaluation of
 *      the rate phase's segments, at a trial state; see struct Module.rates
 *      and struct RateContext
 * 4. Core calls cleanup() during program shutdown
 *
 * For a complete, maintained example implementation (including the
 * supported-modes metadata wiring), start from
 * src/module_system/template/template_module.c and its
 * template_module_info.yaml.
 */

#ifndef MODULE_INTERFACE_H
#define MODULE_INTERFACE_H

#include <stdint.h>

#include "types.h"

/*
 * Pipeline shape (configured in the input YAML, not in module metadata):
 *
 *   pre_timestep (once)
 *     -> [ user-named substep phases, in input order ] x num_substeps
 *     -> post_timestep (once)
 *
 * pre_timestep and post_timestep are fixed optional lifecycle phases. The
 * middle phases are arbitrary in number and named by the user for their
 * physical meaning (e.g. "galaxy_physics", "satellite_mergers"); see
 * struct ModulePhaseConfig in module_registry.h. Within each phase, full-halo
 * and event work precedes galaxy-local work. Adding a phase is purely a YAML
 * change — no enum or struct edits are required.
 *
 * That shape runs per FoF group. Separately, the horizontal driver runs the
 * fixed optional post_snapshot phase once per snapshot, after every FoF group
 * of the snapshot has been processed and before the snapshot is published for
 * later inheritance or written: each of its process_snapshot entries is called
 * in YAML order with the snapshot's whole processed population.
 */

/**
 * @brief   Processing modes for module execution
 *
 * Each mode belongs to exactly one callback family (enum ModuleCallbackFamily);
 * processing_modes.c owns the one table mapping modes to their configuration
 * names and families, and scripts/module_modes.py mirrors it for the metadata
 * generator and validator.
 *
 * FoF family (struct Module.process):
 * - PROCESSING_MODE_FULL_HALO: Module processes entire halo array at once (ngal = full array size)
 * - PROCESSING_MODE_PER_EVENT: Module processes one emitted event target at a time (ngal = 1)
 * - PROCESSING_MODE_BY_GALAXY: Core loops over galaxies, module processes one at a time (ngal = 1)
 *
 * Snapshot family (struct Module.process_snapshot):
 * - PROCESSING_MODE_SNAPSHOT: Module processes one whole snapshot population at once
 *
 * Rate family (struct Module.rates):
 * - PROCESSING_MODE_RATES: Module returns transfer coefficients for one row at a trial state
 *   (only in the rate phase: a phase under modules.phases whose entries are all process_rates)
 *
 * When multiple PROCESSING_MODE_BY_GALAXY modules exist in a phase, they execute in
 * galaxy-major order:
 *   for each galaxy g:
 *     module1(galaxy g)
 *     module2(galaxy g)
 *     module3(galaxy g)
 *
 * This provides better cache locality and matches SAGE behavior.
 */
enum ProcessingMode {
  PROCESSING_MODE_FULL_HALO, /**< Module called once with full halo array */
  PROCESSING_MODE_PER_EVENT, /**< Module called for each emitted event target */
  PROCESSING_MODE_BY_GALAXY, /**< Module called per-galaxy (galaxy-major loop) */
  PROCESSING_MODE_SNAPSHOT,  /**< Module called once with a whole snapshot population */
  PROCESSING_MODE_RATES,     /**< Module called per row for transfer coefficients (rate phase) */
  PROCESSING_MODE_COUNT      /**< Number of processing modes */
};

/**
 * @brief   Callback families: which typed Module callback a processing mode dispatches to
 *
 * A module advertising any mode of a family must provide that family's
 * callback; a family it does not advertise may leave its callback NULL.
 * A later family needs its own enumerator, callback and explicit mode
 * descriptors; no mode is assigned to a family by default.
 */
enum ModuleCallbackFamily {
  MODULE_CALLBACK_FAMILY_FOF,      /**< struct Module.process (per-FoF workspace) */
  MODULE_CALLBACK_FAMILY_SNAPSHOT, /**< struct Module.process_snapshot (whole snapshot) */
  MODULE_CALLBACK_FAMILY_RATE,     /**< struct Module.rates (coefficients for one row) */
};

/**
 * @brief   How a process_snapshot module reaches whole-population quantities
 *
 * Declared in module_info.yaml as `snapshot_distribution` (valid only for a
 * module that advertises process_snapshot) and emitted into the module's
 * generated registration; scripts/module_modes.py mirrors the names.
 *
 * - SNAPSHOT_DISTRIBUTION_SERIAL_ONLY (the default, and the value of a
 *   zero-initialised struct Module): the module assumes the snapshot's complete
 *   population is resident in its callback, so it can run only on one task.
 *   Startup refuses it under modules.post_snapshot when NTask > 1.
 * - SNAPSHOT_DISTRIBUTION_COLLECTIVE: the module obtains every whole-population
 *   quantity through the snapshot collectives (src/core/snapshot_collectives.h),
 *   so each task may hold only its own part of the population.
 */
enum SnapshotDistribution {
  SNAPSHOT_DISTRIBUTION_SERIAL_ONLY = 0, /**< Needs the whole population resident (default) */
  SNAPSHOT_DISTRIBUTION_COLLECTIVE,      /**< Reaches the population through the collectives */
};

/**
 * @brief   Configuration-string name for a processing mode (e.g. "process_full_halo")
 *
 * Returns "unknown" for a value outside the mode table; callers that must
 * reject such a value use processing_mode_family(), which fails closed.
 */
const char *processing_mode_to_string(enum ProcessingMode mode);

/**
 * @brief   Phase-local event payload with producer-scoped identity
 *
 * Events are emitted by process_full_halo producer modules and dispatched
 * only to process_per_event consumers that declare a matching subscription
 * in their module_info.yaml. Routing is resolved at startup; no consumer-side
 * event-code filtering is required in module C code.
 *
 * producer_module_id and event_id are generated by the metadata system and
 * injected by the core at dispatch time — module authors work with the
 * generated constants from _system/generated/event_contracts.h.
 */
struct ModuleEvent {
  int producer_module_id; /**< Generated ID of the emitting module */
  int event_id;           /**< Generated per-producer event ID */
  int source_index;       /**< Source halo index in the FoF workspace */
  int target_index;       /**< Target halo index in the FoF workspace */
  double value0;          /**< Primary scalar payload */
  double value1;          /**< Secondary scalar payload */
};

/**
 * @brief   Consumer subscription record
 *
 * Describes one (producer, event) pair that a consumer module subscribes to.
 * Generated from events.consumes declarations in module_info.yaml and stored
 * in the Module struct so the registry can perform subscription-based routing
 * without string comparisons on the hot path.
 *
 * event_name and producer_name are human-readable strings used for logging
 * and HDF5 run metadata; they are not used for dispatch matching.
 */
struct EventSubscription {
  int producer_module_id;    /**< Expected producer module ID */
  int event_id;              /**< Expected event ID within the producer */
  const char *event_name;    /**< Event name (e.g., "merger"); for metadata */
  const char *producer_name; /**< Producer module name; for metadata */
};

/**
 * @brief   Module execution context
 *
 * Provides modules with access to simulation state, substep information,
 * and core infrastructure. This context is passed to modules during execution.
 *
 * Modules should treat all context fields as read-only - they provide
 * information about the current execution state but should not be modified.
 */
struct ModuleContext {
  /* ===== Snapshot Information ===== */

  /**
   * @brief Current snapshot redshift
   *
   * Redshift of the current snapshot being processed. Use for
   * redshift-dependent physics (e.g., UV background, cooling rates).
   */
  double redshift;

  /**
   * @brief Current cosmic time (lookback time from z=0)
   *
   * Time at current snapshot in internal units.
   * Use for time-dependent physics.
   */
  double time;

  /**
   * @brief Current snapshot number
   *
   * Index of current snapshot (0 = z=127, increasing towards z=0).
   */
  int snapshot_number;

  /* ===== Sub-stepping Information ===== */

  /**
   * @brief Current substep number (0-indexed)
   *
   * Which substep we're in (0 to num_substeps-1).
   * Modules in pre_timestep and post_timestep phases will see substep_number=0.
   */
  int substep_number;

  /**
   * @brief Total number of substeps
   *
   * Total substeps for this timestep. In fixed mode this is the configured
   * SubSteps value (with 0 treated as 1); in dynamic mode it is scheme-derived.
   */
  int num_substeps;

  /**
   * @brief Total time interval for this timestep
   *
   * Time between previous snapshot and current snapshot.
   * time_interval = Age[prev] - Age[current]
   */
  double time_interval;

  /**
   * @brief Cosmic time at current substep midpoint
   *
   * Interpolated midpoint time for this substep.
   * substep_time = (time + time_interval) - (substep_number + 0.5) * substep_dt
   */
  double substep_time;

  /**
   * @brief Time interval for this substep
   *
   * Shared time step for this substep.
   * substep_dt = time_interval / num_substeps
   * Model packages may provide per-object helpers for module integration.
   */
  double substep_dt;

  /* ===== Halo Information ===== */

  /**
   * @brief Index of central halo in the FoF workspace array
   *
   * Index of the Type 0 central galaxy for this FOF group.
   * All galaxies in the array belong to the same FOF group.
   */
  int central_index;

  /**
   * @brief Pointer to central galaxy for this FOF group
   *
   * Direct access to the Type 0 central galaxy (workspace row central_index).
   * This allows process_by_galaxy modules to access central galaxy properties
   * when processing satellites. The core re-points it whenever records created
   * by module_create_record() are committed (the rows may move), so read it
   * afresh in every callback rather than keeping a copy.
   *
   * Use cases:
   * - Access central's Vvir for ejection calculations
   * - Modify central's HotGas/EjectedGas from satellite modules
   * - Read central's properties for satellite physics
   *
   * Always non-NULL during module execution. Safe to dereference.
   */
  struct Halo *central_galaxy;

  /* ===== Event Information ===== */

  /**
   * @brief Active event payload for PROCESSING_MODE_PER_EVENT invocations
   *
   * NULL for PROCESSING_MODE_FULL_HALO and PROCESSING_MODE_BY_GALAXY calls.
   * Non-NULL only when core is dispatching one emitted event.
   */
  const struct ModuleEvent *active_event;

  /* ===== Configuration Access ===== */

  /**
   * @brief Read-only access to configuration parameters
   *
   * Provides modules with access to simulation parameters (cosmology, units,
   * etc.). Modules should NOT modify these parameters.
   */
  const struct MimicConfig *params;
};

/**
 * @brief   Snapshot-wide module execution context
 *
 * Passed to struct Module.process_snapshot for one snapshot population. It
 * deliberately carries only snapshot-level state: there is no FoF central, no
 * active event, no substep and no common galaxy timestep, because a snapshot
 * population spans every FoF group and has none of these. The context is
 * owned by the caller and valid only for the duration of one callback.
 */
struct SnapshotContext {
  /** Index of the snapshot being processed (0 = earliest, increasing towards z=0) */
  int snapshot_number;

  /** Redshift of the snapshot */
  double redshift;

  /** Lookback time from z=0 at the snapshot, in internal time units (same as ModuleContext.time) */
  double time;

  /** Read-only configuration (cosmology, units, model parameters) */
  const struct MimicConfig *params;
};

/**
 * @brief   Context of one rate-law evaluation
 *
 * Passed to struct Module.rates for one row at one trial state. It carries
 * what a law needs to evaluate and nothing about how the core integrates: there
 * is no solver step, substep index or substep count, so a law cannot depend on
 * the integration path. The context is owned by the caller and valid only for
 * the duration of one callback; modules treat every field as read-only.
 */
struct RateContext {
  /** Index of the snapshot being processed (0 = earliest, increasing towards z=0) */
  int snapshot_number;

  /** Redshift of the snapshot */
  double redshift;

  /**
   * Lookback time from z=0, in internal time units (same convention as
   * ModuleContext.time), at the evaluation point and on the evaluated row's own
   * clock: rows with different elapsed times see different values.
   */
  double time;

  /**
   * Scratch copy of the FoF central at the trial state, or NULL.
   *
   * Non-NULL only for a module that declares `reads_central: true`; for every
   * other module it is NULL, so a law that did not declare the read cannot
   * depend on another record; a transfer to or from the central does not
   * declare it. The pointee is core-owned scratch: read it, never
   * write it, and never retain the pointer past the callback.
   */
  const struct Halo *central;

  /** Read-only configuration (cosmology, units, model parameters) */
  const struct MimicConfig *params;
};

/** A transfer end that is no record's reservoir: a source's donor or a sink's recipient */
#define RATE_TRANSFER_EXTERNAL (-1)

/**
 * @brief   Kind of a declared rate transfer, decided by its two ends
 *
 * The kind fixes what the law's coefficient for the transfer means. Generated
 * from `rates.transfers` in module_info.yaml; scripts/module_modes.py mirrors
 * the names (TRANSFER_KINDS).
 */
enum RateTransferKind {
  RATE_TRANSFER_INTERNAL,      /**< Reservoir to reservoir of one total; specific rate (1/time) */
  RATE_TRANSFER_SINK,          /**< Reservoir to external; specific rate (1/time) */
  RATE_TRANSFER_SOURCE,        /**< External to a reservoir or tracer; absolute rate */
  RATE_TRANSFER_SLAVED_SOURCE, /**< External, a dimensionless multiple of its master's flux */
};

/**
 * @brief   Which record holds one end of a transfer
 *
 * Declared as `from_record` for the donor and `to_record` for the recipient
 * (`self`, the default, or `central`); an external end has no record and is
 * always RATE_RECORD_SELF. An internal transfer never runs from the central to
 * the evaluated row. scripts/module_modes.py mirrors the names
 * (TRANSFER_RECORDS).
 */
enum RateTransferRecord {
  RATE_RECORD_SELF,    /**< The evaluated row's own record */
  RATE_RECORD_CENTRAL, /**< The FoF central's record (on the central, its own) */
};

/**
 * @brief   One transfer a process_rates module declares (generated, read-only)
 *
 * Generated into module_init.c from `rates.transfers`, one descriptor per
 * transfer in declaration order, so a descriptor's position in its module's
 * table equals its coefficient_index. Ends hold reservoir table indices
 * (enum ReservoirIndex in generated/reservoir_table.h) or RATE_TRANSFER_EXTERNAL.
 */
struct RateTransfer {
  /** Transfer name as declared; unique within its module */
  const char *name;

  /** Slot the module's law writes this transfer's coefficient to */
  int coefficient_index;

  /**
   * Position in the global transfer index, which orders every compiled rate
   * module's transfers by (module name, declaration order)
   */
  int global_index;

  /** What the coefficient means (see enum RateTransferKind) */
  enum RateTransferKind kind;

  /** Donor: a reservoir table index, or RATE_TRANSFER_EXTERNAL for a source */
  int from;

  /** Recipient: a reservoir table index (a tracer only for a source), or RATE_TRANSFER_EXTERNAL */
  int to;

  /**
   * Record the transfer takes from. With RATE_RECORD_CENTRAL the law is still
   * evaluated on every row, and its coefficient is a specific rate on the
   * central's reservoir, over the central's time interval
   */
  enum RateTransferRecord from_record;

  /** Record that receives the transfer */
  enum RateTransferRecord to_record;

  /** Global index of a slaved source's master transfer, else -1 */
  int slaved_master;

  /** A slaved source's master as declared, "<module>.<transfer>", else NULL */
  const char *slaved_to;
};

/**
 * @brief   One observer a process_rates module declares (generated, read-only)
 *
 * An observer accumulates the committed amount of one of its module's
 * transfers into a property of reservoir kind `observer`, on the row whose law
 * was evaluated, also when the transfer took from the central.
 */
struct RateObserver {
  /** Reservoir table index of the observer property */
  int property;

  /** Coefficient index, in the same module, of the observed transfer */
  int transfer;
};

/**
 * @brief Emit a phase-local event for subscribed PROCESSING_MODE_PER_EVENT consumers
 *
 * Intended for producer modules running in PROCESSING_MODE_FULL_HALO.
 * Events are dispatched immediately to subscribed consumers and cleared at
 * phase end. The core injects the caller's producer_module_id automatically;
 * the caller supplies only the per-producer event_id (a generated constant
 * from _system/generated/event_contracts.h).
 *
 * Only consumers that declared a matching subscription in their module_info.yaml
 * receive the event — no consumer-side event-code checks are needed.
 *
 * @param ctx           Module context from current process() call
 * @param event_id      Generated per-producer event ID (e.g.,
 *                      SAGE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER)
 * @param source_index  Source halo index in the FoF workspace (a committed row)
 * @param target_index  Target halo index in the FoF workspace (a committed row)
 * @param value0        Primary scalar payload
 * @param value1        Secondary scalar payload
 * @return 0 on success, non-zero on failure
 *
 * Failure cases: invalid context, invalid halo indices (including a row created
 * by module_create_record() during the running callback, which is not committed
 * until the callback returns), calling outside
 * PROCESSING_MODE_FULL_HALO dispatch, calling during post_snapshot dispatch
 * (a snapshot callback can neither emit nor consume FoF events), or calling
 * from a process_rates callback, with any context (refused naming the module). The phase event
 * buffer grows to fit whatever is emitted (module_registry.c); only its structural ceiling
 * (MAX_HALO_ARRAY_SIZE) is unrecoverable, and that aborts via FATAL_ERROR rather than returning
 * non-zero, since it is not something a caller can meaningfully handle.
 *
 * Special case for direct module unit tests: when neither a FoF phase nor
 * post_snapshot dispatch is active, the event is dropped and 0 is returned.
 */
int module_emit_event(struct ModuleContext *ctx, int event_id, int source_index, int target_index,
                      double value0, double value1);

/**
 * @brief   Create a galaxy record hosted by a workspace row (record-creation contract)
 *
 * Lets a PROCESSING_MODE_FULL_HALO module add records to the FoF group it is
 * processing, so that every later module, phase, substep and by-galaxy pass of
 * the same snapshot, the output, and the next snapshot's inheritance see them
 * as ordinary rows. This Doxygen is the normative statement of the contract;
 * docs/DEVELOPER-GUIDE.md "Record Creation Contract" explains it and must agree.
 *
 * API. Legal only while a process_full_halo callback is running, the same gate
 * as module_emit_event(). @p host_index must name a committed workspace row of
 * Type 0 or 1 with a non-NULL galaxy that was present when the pipeline
 * started: created rows cannot host. The host is also its subhalo slice's
 * Type 0/1 row as inheritance assembled it, whose index set_local_centrals()
 * (inheritance.c) wrote into every row of the slice as CentralHalo, so a host
 * must have CentralHalo == @p host_index; a row a module promoted to Type 1 is
 * refused. "Per host" below means per such row. On success the function returns the new
 * row's future logical index (>= the committed row count, i.e. the @p ngal the
 * callback received) and sets *@p row to a staged row the caller may fill until
 * its callback returns. The pointer stays valid across further creations in the
 * same callback and must not be used after it returns.
 *
 * Initialisation. The staged row is a full struct copy of the host passed
 * through make_orphan() (inheritance.h): Type 2, Mvir and Len zero, deltaMvir =
 * -host Mvir, Rvir and Vvir kept, and the infall fields set to the host's
 * current Mvir, Vvir and Vmax for a Type 0 host or kept as the host's recorded
 * infall values for a Type 1 host. Every other halo-side field starts as the
 * host's: HaloNr, CentralHalo, CentralMvir, UniqueCentralGalaxyID, SnapNum, dT,
 * Pos and Vel, and equally the catalogue fields such as MostBoundID, Spin, Vmax
 * and VelDisp, so a consumer must not match created rows to halos or to each
 * other by MostBoundID (every created row shares its host's). UniqueGalaxyID
 * is the created ID below, and galaxy is a fresh slot from the workspace's
 * galaxy pool initialised by init_galaxy_defaults(). The module then sets
 * whatever physics it owns.
 *
 * Commit. When the callback returns, before the next module runs and before
 * the phase's post-callback safety dispatch of any undelivered event, the core
 * appends every staged row in creation order to the end of the workspace,
 * records each row's host, and refreshes ctx->central_galaxy and the
 * event-dispatch view. Events the callback emitted were already delivered as it
 * emitted them, against the committed rows only, so none can name a row it
 * created (module_emit_event() rejects such an index); later callbacks may. The
 * next module receives the complete array; by-galaxy passes visit created rows
 * like any other; later phases and substeps see them.
 *
 * Output. The marshaller emits each subhalo slice's surviving rows followed by
 * the surviving rows created on hosts in that slice, in creation order, so the
 * created rows are inherited at the next snapshot as Type 2 rows of the host's
 * descendant, with their UniqueGalaxyID unchanged. A created row retired to
 * Type 3 before output is dropped like any other.
 *
 * Identity. UniqueGalaxyID = -(1 + ordinal + MAX_CREATED_RECORDS_PER_HOST *
 * (row + rows_per_unit * unit)) (mimic_encode_created_galaxy_id(), galaxy_id.h),
 * with row = host HaloNr + row_offset (see struct RecordIdentitySpace), (unit,
 * rows_per_unit) the driver's published identity space and `ordinal` the host's
 * created-record count within the FoF step, in creation order
 * (mimic_decode_created_galaxy_id() inverts it). Created IDs are negative,
 * unique run-wide and deterministic for a fixed dataset and run file; they are
 * identical across rank counts of one driver (row_offset makes a task's row its
 * global row) but not identical across drivers. Under the vertical driver rows_per_unit
 * is the largest forest over the run's first_file..last_file range, so a run
 * over a subset of files can give the same host a different created ID when the
 * largest forest lies outside the shared range, as positive IDs already shift
 * with the forest offset in subset runs.
 *
 * Memory. Created galaxies come from the workspace's pool and created rows end
 * in the output buffer; the staging and per-host ordinal scratch is
 * run-persistent, grow-to-high-water MEM_HALOS memory released at driver
 * teardown (module_release_record_creation_scratch(), module_registry.h).
 *
 * Footguns. A module creating in a substep phase creates once per substep
 * unless it guards on ctx->substep_number. The staged row pointer is
 * callback-scoped. Retiring a subhalo slice's only Type 0/1 row while leaving
 * created dependants makes the next snapshot's inheritance fatal, as it does
 * for tree orphans. A module cannot tell its dispatch mode from ModuleContext:
 * a module that creates must be configured as process_full_halo, and any other
 * configuration fails at its first creation call.
 *
 * @param ctx         Module context from the running process() call
 * @param host_index  Workspace index of the host row (a committed Type 0/1 row)
 * @param row         Receives the staged row on success, NULL on failure
 * @return The future logical index (>= 0) on success; -1 with an ERROR_LOG
 *         naming the module and the reason when called outside a running
 *         process_full_halo callback (including from by-galaxy, per-event and
 *         snapshot callbacks and from init()), when @p host_index is outside the
 *         committed rows or names a created row, when the host is not Type 0 or 1,
 *         has no galaxy or is not its slice's assembled Type 0/1 row (CentralHalo
 *         names another row), when the host already has MAX_CREATED_RECORDS_PER_HOST
 *         created records in this FoF step, or when the run's identity space
 *         does not fit int64 (the message carries units, rows_per_unit, the
 *         radix and the driver name). A failed call stages no row and allocates
 *         no galaxy. Two core-invariant breaches abort the run (FATAL_ERROR)
 *         instead of returning, because no module can cause or handle them: a
 *         workspace the core did not set up for creation (base_count, the
 *         created-host map or the pool), and a host whose HaloNr or unit lies
 *         outside the identity space the driver published, or a space published
 *         as fitting that does not fit int64 (re-derived on every creation, so a
 *         mis-built descriptor never reaches the encoder's assert()). Under the
 *         vertical driver's multiplier fallback the HaloNr bound is the reader's
 *         forest-size guard; otherwise this is a driver defect, unlike the
 *         recoverable fits == false refusal above.
 */
int module_create_record(struct ModuleContext *ctx, int host_index, struct Halo **row);

/**
 * @brief   Galaxy physics module interface
 *
 * All galaxy physics modules must implement this interface. The core calls
 * these functions at appropriate points in the execution pipeline.
 *
 * KEY DESIGN: Modules are simple - they implement physics through one typed
 * callback per callback family they advertise: process() for the FoF modes,
 * process_snapshot() for the snapshot mode, rates() for the rate mode. The module doesn't specify
 * its execution phase or processing mode - those are configuration details specified in the input
 * YAML file. This makes modules maximally reusable.
 */
struct Module {
  /**
   * @brief Module name (must be unique)
   *
   * Used for logging, diagnostics, and runtime configuration. Should be
   * lowercase with underscores, e.g., "stellar_mass", "cooling_sd93",
   * "star_formation_ks98".
   */
  const char *name;

  /**
   * @brief Initialize module
   *
   * Called once during program startup. Use for:
   * - Loading module parameters from configuration
   * - Allocating persistent memory
   * - Initializing lookup tables
   * - Logging module configuration
   *
   * @return 0 on success, non-zero on failure
   */
  int (*init)(void);

  /**
   * @brief Process halos in a FOF group (FoF callback family)
   *
   * Required when the module advertises any FoF mode (process_full_halo,
   * process_per_event, process_by_galaxy) and NULL otherwise.
   * May be called:
   * - Once or multiple times per timestep (depends on phase and substeps)
   * - With full halo array (ngal > 1, process_full_halo)
   * - With one event target halo (ngal = 1, process_per_event)
   * - With single galaxy (ngal = 1, process_by_galaxy)
   *
   * The halos array is the FoF workspace (temporary processing space). All
   * halos in the array belong to the same FOF group at the same snapshot. It
   * may move between callbacks when created records are committed (see
   * module_create_record()), never during one.
   *
   * Modules should:
   * - Update galaxy properties (halos[i].galaxy->SomeProperty)
   * - Preserve halo properties (read-only)
   * - Handle all halo types (central, satellite, orphan)
   * - Access simulation/substep context via ctx
   * - Use substep context or model-local helpers for time integration
   *
   * @param ctx   Module execution context (redshift, time, substep info, params)
   * @param halos Array of halos in the FOF group (the FoF workspace)
   * @param ngal  Number of halos in the array (1 if process_by_galaxy or
   *              process_per_event, >1 if process_full_halo)
   * @return 0 on success, non-zero on failure
   */
  int (*process)(struct ModuleContext *ctx, struct Halo *halos, int ngal);

  /**
   * @brief Process one whole snapshot population (snapshot callback family)
   *
   * Called once per snapshot, in post_snapshot YAML order, by the horizontal
   * driver after every FoF group of the snapshot has been processed and
   * before the snapshot is published for inheritance or written, so its
   * galaxy writes reach later callbacks, descendants and the snapshot's own
   * output. Required when the module advertises PROCESSING_MODE_SNAPSHOT and
   * NULL otherwise; process() is likewise NULL for a module advertising no FoF
   * mode. Registration rejects a missing callback for any advertised family.
   *
   * Borrowed-view contract:
   * - @p halos is the caller's current-generation storage for the snapshot,
   *   borrowed for this call only. Neither it nor any pointer reached through
   *   it may be retained after the callback returns.
   * - @p count is the population size. Zero is a valid call, and @p halos may
   *   then be NULL or non-NULL. For a positive count, @p halos is non-NULL and
   *   every halos[i].galaxy is non-NULL.
   * - Index with int64_t over [0, count); never narrow the count to int.
   * - The only permitted writes are galaxy properties through
   *   halos[i].galaxy. A callback must not reorder or resize the population,
   *   change any halo field or pointer, or interpret CentralHalo as an offset
   *   into this array: CentralHalo is a FoF-workspace-local index.
   *
   * The const qualifier is shallow: it rejects writes to halo fields and
   * pointers at compile time, while halos[i].galaxy stays a mutable pointer.
   * The project warning set does not include -Wcast-qual, so three
   * violations compile silently and are forbidden by contract rather than by
   * the compiler: casting away const to write a halo, retaining @p halos (or
   * a pointer derived from it) in static or heap storage, and indexing
   * @p halos by CentralHalo. Every review of a snapshot callback checks for
   * these three patterns explicitly.
   *
   * @param ctx   Snapshot context (snapshot number, redshift, time, params)
   * @param halos Borrowed snapshot population (see contract above)
   * @param count Number of entries in @p halos (>= 0)
   * @return 0 on success, non-zero on failure
   */
  int (*process_snapshot)(const struct SnapshotContext *ctx, const struct Halo *halos,
                          int64_t count);

  /**
   * @brief Return the transfer coefficients of one row (rate callback family)
   *
   * Required when the module advertises PROCESSING_MODE_RATES and NULL
   * otherwise; registration rejects a missing callback. The rate phase calls it
   * for each active row (a galaxy, Type != 3) at every law evaluation of a
   * segment; it may neither emit events nor create records.
   *
   * @p halo is a core-owned scratch copy of one row whose galaxy holds the trial
   * state; read it, never write it. @p coefficients has one zeroed slot per
   * transfer the module declares, which the callback fills with finite,
   * non-negative values. @p ctx carries the evaluation's time and the central
   * (see struct RateContext). The const qualifier is shallow, so it does not by
   * itself stop a write through halo->galaxy: purity is checked at run time, not
   * by the signature.
   *
   * @param ctx          Rate context (snapshot, redshift, the row's own time, central, params)
   * @param halo         Scratch copy of the row at the trial state
   * @param coefficients One slot per declared transfer, zeroed before the call
   * @return 0 on success, non-zero on failure
   */
  int (*rates)(const struct RateContext *ctx, const struct Halo *halo, double *coefficients);

  /**
   * @brief Cleanup module
   *
   * Called once during program shutdown. Use for:
   * - Freeing persistent memory
   * - Closing files
   * - Logging final statistics
   *
   * @return 0 on success, non-zero on failure
   */
  int (*cleanup)(void);

  /**
   * @brief Supported processing modes for this module
   *
   * Declares which processing modes this module can execute in:
   * - PROCESSING_MODE_FULL_HALO: Module processes full halo array (array-based operations)
   * - PROCESSING_MODE_PER_EVENT: Module processes one event target at a time
   * - PROCESSING_MODE_BY_GALAXY: Module processes one galaxy at a time (per-galaxy operations)
   * - PROCESSING_MODE_SNAPSHOT: Module processes one whole snapshot population
   * - PROCESSING_MODE_RATES: Module returns transfer coefficients for one row
   *
   * Set via module_info.yaml (supported_processing_modes field).
   * Runtime directory modules must declare this explicitly. Standalone
   * fallback modules advertise exactly the three FoF modes.
   *
   * Runtime validation ensures modules are only configured with supported modes.
   *
   * Example array (generated from metadata):
   *   static const enum ProcessingMode my_module_modes[] = {PROCESSING_MODE_BY_GALAXY};
   *
   * Example usage in Module struct:
   *   .supported_processing_modes = my_module_modes,
   *   .num_supported_modes = 1
   */
  const enum ProcessingMode *supported_processing_modes;

  /**
   * @brief Number of supported processing modes
   *
   * Length of the supported_processing_modes array. Must be > 0;
   * module_registry_add() rejects an empty list.
   */
  int num_supported_modes;

  /**
   * @brief How this module's process_snapshot reaches the whole population
   *
   * Set via module_info.yaml (snapshot_distribution field, process_snapshot
   * modules only); SNAPSHOT_DISTRIBUTION_SERIAL_ONLY when omitted and for every
   * module without process_snapshot. module_system_init() refuses a module that
   * is not SNAPSHOT_DISTRIBUTION_COLLECTIVE under modules.post_snapshot when
   * NTask > 1. See enum SnapshotDistribution.
   */
  enum SnapshotDistribution snapshot_distribution;

  /* ===== Event System (generated from module_info.yaml events section) ===== */

  /**
   * @brief Producer module ID for event dispatch (0 if not a producer)
   *
   * Assigned at code-generation time from the sorted list of producer modules.
   * Injected into ModuleEvent.producer_module_id before calling process() so
   * consumers can verify event origin via subscription tables.
   * Generated constant: MODULE_ID_<UPPERCASE_MODULE_NAME> in event_contracts.h.
   */
  int module_id;

  /**
   * @brief Consumer event subscriptions (NULL if not a consumer)
   *
   * Points to a generated array of EventSubscription records describing which
   * (producer, event) pairs this module subscribes to. The dispatch loop checks
   * these before calling process_per_event consumers — no C-level event-code
   * filtering is needed in module code.
   * Populated in module_init.c from events.consumes in module_info.yaml.
   */
  const struct EventSubscription *subscriptions;

  /**
   * @brief Length of subscriptions array (0 if not a consumer)
   *
   * Must be > 0 for any module configured as process_per_event; validated
   * during module_system_init().
   */
  int num_subscriptions;

  /**
   * @brief Valid emitted event IDs for producer modules (NULL if not a producer)
   *
   * Points to a generated array of event_id values this module declared in
   * events.emits. module_emit_event() validates against this array at emit time
   * so undeclared or wrong event IDs fail immediately rather than silently
   * routing to no one.
   * Populated in module_init.c from events.emits in module_info.yaml.
   */
  const int *emitted_event_ids;

  /**
   * @brief Length of emitted_event_ids array (0 if not a producer)
   */
  int num_emitted_events;

  /* ===== Rate Mode (generated from module_info.yaml rates section) ===== */

  /**
   * @brief Transfers the rates() callback returns coefficients for (NULL if not a rate module)
   *
   * Points to a generated table of the module's `rates.transfers`, in
   * declaration order: entry i describes coefficients[i]. Populated in
   * module_init.c for a module advertising process_rates.
   */
  const struct RateTransfer *rate_transfers;

  /**
   * @brief Length of rate_transfers (0 if not a rate module), the number of coefficient slots
   */
  int num_rate_transfers;

  /**
   * @brief Observers of the module's transfers (NULL if it declares none)
   *
   * Points to a generated table of the module's `rates.observers`.
   */
  const struct RateObserver *rate_observers;

  /**
   * @brief Length of rate_observers (0 if it declares none)
   */
  int num_rate_observers;

  /**
   * @brief Whether the law reads the FoF central through RateContext.central
   *
   * Set via `rates.reads_central` (default false). Only a module that declares
   * it is given a non-NULL central (see struct RateContext).
   */
  bool reads_central;

  /* ===== Discrete-phase ledger (generated from module_info.yaml changes_totals) ===== */

  /**
   * @brief Conserved totals this module's discrete callbacks may change (NULL if none)
   *
   * Points to a generated table of the total names the module lists in
   * `changes_totals`. Read only when a rate phase is configured: the core then
   * sums each conserved total over the FoF workspace's active rows around every
   * dispatch unit of a discrete phase, and a change the unit's declarations do
   * not cover is fatal (module_registry.h, "Discrete-phase ledger"). Each name is
   * resolved against the generated reservoir table at startup.
   */
  const char *const *changes_totals;

  /**
   * @brief Length of changes_totals (0 if the module declares none)
   */
  int num_changes_totals;
};

#endif // MODULE_INTERFACE_H
