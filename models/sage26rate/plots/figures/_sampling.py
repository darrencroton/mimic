"""
Random sampling shared by the SAGE26 scatter figures.

A figure that draws more galaxies than it can show takes a seeded random sample of at most
``dilute`` of them. Each figure passes its own ``random.Random`` (seeded 2222) as ``rng`` and its
own cap as ``dilute``, so the sample a figure draws does not depend on any other figure.
"""


def draw_sample(candidates, rng, dilute):
    """
    Return the galaxies to draw: all candidates, or a random sample of ``dilute`` of them.

    Args:
        candidates: Indices of the selected galaxies.
        rng: The figure's seeded random.Random.
        dilute: Largest number of galaxies to draw.

    Returns:
        ``candidates`` itself when it holds at most ``dilute`` galaxies, otherwise a list of
        ``dilute`` of its elements in random order.
    """
    if len(candidates) > dilute:
        return rng.sample(list(candidates), dilute)
    return candidates
