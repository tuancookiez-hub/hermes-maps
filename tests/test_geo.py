import pytest

from mapcore import geo


def test_contains_across_the_antimeridian():
    ring = [[170, -5], [-170, -5], [-170, 5], [170, 5]]
    assert geo.contains(ring, 180, 0)
    assert geo.contains(ring, -175, 0)
    assert geo.contains(ring, 175, 0)
    assert not geo.contains(ring, 0, 0)


def test_contains_outside():
    assert not geo.contains([[0, 0], [2, 0], [2, 2], [0, 2]], 3, 1)


def test_area_of_one_degree_cell_at_the_equator():
    assert geo.area_km2([[0, 0], [1, 0], [1, 1], [0, 1]]) == pytest.approx(12364, rel=0.01)


def test_clean_ring_drops_repeated_last_point():
    assert len(geo.clean_ring([[0, 0], [1, 0], [1, 1], [0, 0]])) == 3


def test_bbox_across_the_antimeridian_keeps_real_longitudes():
    assert geo.bbox([[170, -5], [-170, -5], [-170, 5], [170, 5]]) == [170, -5, -170, 5]
