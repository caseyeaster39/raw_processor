import pytest

from raw_processor.interactive import parse_selection


@pytest.mark.parametrize('text, expected', [
    ('', []),
    ('   ', []),
    ('a', [1, 2, 3, 4, 5]),
    ('ALL', [1, 2, 3, 4, 5]),
    ('2', [2]),
    ('3 1', [1, 3]),
    ('1,3, 5', [1, 3, 5]),
    ('2-4', [2, 3, 4]),
    ('4-2', [2, 3, 4]),
    ('1 2-3 3', [1, 2, 3]),
])
def test_valid_selections(text, expected):
    assert parse_selection(text, 5) == expected


@pytest.mark.parametrize('text', ['0', '6', '-1', '2-9', 'abc', '1.5', '1 x', '2-'])
def test_invalid_selections_are_rejected_whole(text):
    with pytest.raises(ValueError):
        parse_selection(text, 5)
