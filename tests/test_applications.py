from nemoshell.applications import normalize_name, score_application


def test_normalize_application_name_handles_punctuation():
    assert normalize_name("Custom_Projects") == "custom projects"


def test_gta_v_resolves_to_grand_theft_auto_variants():
    assert score_application("GTA V", "Grand Theft Auto V Legacy") == 1.0
    assert score_application("GTA 5", "Grand Theft Auto V Enhanced") == 1.0


def test_unrelated_application_scores_low():
    assert score_application("GTA V", "Visual Studio Code") < 0.5
