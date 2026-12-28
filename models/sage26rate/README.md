# sage26rate Model Package

**sage26rate** will hold a rate version of [`sage26`](../sage26/README.md) as an example of Mimic's rate mode, and is not a published model. At this stage it is a stepped copy of that package, with its modules renamed to `sage26rate_*`: the same physics, timestep scheme and default parameter values. Its baryonic reservoirs, their metals and the bulge pair (`BulgeMass`, `MetalsBulgeMass`) are double precision, and the reservoirs and their metals are declared as conserved quantities, so its galaxies differ from `sage26`'s at the level of rounding.

It ships run files for mini-Millennium (vertical and horizontal) and Millennium in `input/`, so build and run it with `MODEL=sage26rate` and the matching `SIMULATION`. The science scope, pipeline, parameters and figures are described in [`models/sage26/README.md`](../sage26/README.md).

## Licence and Attribution

The package implements SAGE26, which is released under the MIT licence, Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE). SAGE26's licence is reproduced verbatim in [`LICENSE-SAGE26`](LICENSE-SAGE26), and every source file and header derived from SAGE26 carries a one-line notice pointing to it; Mimic's own MIT licence is the repository's [`LICENSE.txt`](../../LICENSE.txt). Redistributions of Mimic that include this package must keep both notices. SAGE26's software citation (its `CITATION.cff` at v1.1.2) is: Bradley, M. and Croton, D. J., *SAGE26: Semi-Analytic Galaxy Evolution model*, version 1.1.2, released 2026-12-13, Swinburne University of Technology, doi:10.5281/zenodo.24966616, <https://github.com/MBradley1985/SAGE26>; its preferred paper citation is the Bradley et al. (2026) entry under [References in `models/sage26/README.md`](../sage26/README.md#references).
