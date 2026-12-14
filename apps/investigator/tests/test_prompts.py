def test_every_category_is_defined_for_the_model() -> None:
    from faultline_investigator.models import Category
    from faultline_investigator.prompts import CATEGORY_GUIDE, HYPOTHESIZE_SYSTEM

    assert CATEGORY_GUIDE in HYPOTHESIZE_SYSTEM
    for category in Category:
        assert f"- {category.value}:" in CATEGORY_GUIDE
