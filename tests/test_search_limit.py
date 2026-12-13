import pytest


class TestSearchLimit(object):
    def test_search_limit_zero_raises_value_error(self, ram_index):
        index = ram_index
        query = index.parse_query("sea whale", ["title", "body"])
        with pytest.raises(ValueError):
            index.searcher().search(query, 0)
