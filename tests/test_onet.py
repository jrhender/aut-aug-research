import pytest

from h1.onet import gwa_id_from_dwa


def test_gwa_is_the_five_component_prefix():
    assert gwa_id_from_dwa("4.A.2.a.1.I01.D01") == "4.A.2.a.1"
    assert gwa_id_from_dwa("4.A.1.a.1.I03.D12") == "4.A.1.a.1"


@pytest.mark.parametrize(
    "bad",
    [
        "4.A.2.a.1",          # a GWA, not a DWA
        "4.A.2.a.1.I01",      # an IWA, not a DWA
        "4.A.2.a.1.I01.D01.X",  # too many components
        "4.A.2.a.1.X01.D01",  # sixth component is not an IWA
        "4.A.2.a.1.I01.X01",  # seventh component is not a DWA
        "",
    ],
)
def test_malformed_ids_raise(bad):
    with pytest.raises(ValueError):
        gwa_id_from_dwa(bad)
