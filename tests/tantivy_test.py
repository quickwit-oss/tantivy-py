from io import BytesIO

import copy
import datetime
import json
import pickle
from itertools import groupby

import pytest

import tantivy
from conftest import build_schema, build_schema_numeric_fields
from tantivy import (
    Document,
    Index,
    SchemaBuilder,
    SnippetGenerator,
    Query,
    Occur,
    FieldType,
)
from tantivy.tantivy import DocAddress, SearchResult, Searcher


class TestClass(object):
    def test_simple_search_in_dir(self, dir_index):
        _, index = dir_index
        query = index.parse_query("sea whale", ["title", "body"])

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_simple_search_after_reuse(self, dir_index):
        index_dir, _ = dir_index
        index = Index(build_schema(), str(index_dir))
        query = index.parse_query("sea whale", ["title", "body"])

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_simple_search_in_ram(self, ram_index):
        index = ram_index
        query = index.parse_query("sea whale", ["title", "body"])

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]

    def test_simple_search_in_spanish(self, spanish_index):
        index = spanish_index
        query = index.parse_query("vieja", ["title", "body"])

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        search_doc = index.searcher().doc(doc_address)
        assert search_doc["title"] == ["El viejo y el mar"]

    def test_and_query(self, ram_index):
        index = ram_index
        query = index.parse_query(
            "title:men AND body:summer", default_field_names=["title", "body"]
        )
        # look for an intersection of documents
        searcher = index.searcher()
        result = searcher.search(query, 10)

        # summer isn't present
        assert len(result.hits) == 0

        query = index.parse_query("title:men AND body:winter", ["title", "body"])
        result = searcher.search(query)

        assert len(result.hits) == 1

    def test_parse_query_conjunction_by_default(self, ram_index):
        index = ram_index
        # not a perfect comparison, but it's simple and does the job
        assert repr(index.parse_query("men winter", ["title"], conjunction_by_default=False)) == repr(index.parse_query("men OR winter", ["title"], conjunction_by_default=True))
        assert repr(index.parse_query("men winter", ["title"], conjunction_by_default=True)) == repr(index.parse_query("men AND winter", ["title"], conjunction_by_default=True))

    def test_doc_freq(self, ram_index):
        index = ram_index
        searcher = index.searcher()
        doc_freq = searcher.doc_freq("body", "and")
        assert doc_freq == 3

    def test_and_aggregate(self, ram_index_numeric_fields):
        index = ram_index_numeric_fields
        query = Query.all_query()
        agg_query = {
            "top_hits_req": {
                "top_hits": {
                    "size": 2,
                    "sort": [{"rating": "desc"}],
                    "from": 0,
                    "docvalue_fields": ["rating", "id", "body"],
                }
            }
        }
        searcher = index.searcher()
        result = searcher.aggregate(query, agg_query)
        assert isinstance(result, dict)
        assert "top_hits_req" in result
        assert len(result["top_hits_req"]["hits"]) == 2
        for hit in result["top_hits_req"]["hits"]:
            assert len(hit["docvalue_fields"]) == 3

        assert result == json.loads("""
{
"top_hits_req": {
    "hits": [
      {
        "sort": [ 13840124604862955520 ],
        "docvalue_fields": {
          "id": [ 2 ],
          "rating": [ 4.5 ],
          "body": [ "a", "few", "miles", "south", "of", "soledad", "the", "salinas", "river", "drops", "in", "close", "to", "the", "hillside",
            "bank", "and", "runs", "deep", "and", "green", "the", "water", "is", "warm", "too", "for", "it", "has", "slipped", "twinkling",
            "over", "the", "yellow", "sands", "in", "the", "sunlight", "before", "reaching", "the", "narrow", "pool",
            "on", "one", "side", "of", "the", "river", "the", "golden", "foothill", "slopes", "curve", "up",
            "to", "the", "strong", "and", "rocky", "gabilan", "mountains", "but", "on", "the", "valley", "side", "the",
            "water", "is", "lined", "with", "trees", "willows", "fresh", "and", "green", "with", "every", "spring", "carrying", "in", "their", "lower", "leaf",
            "junctures", "the", "debris", "of", "the", "winter", "s", "flooding", "and", "sycamores", "with", "mottled", "white", "recumbent", "limbs",
            "and", "branches", "that", "arch", "over", "the", "pool" ]
        }
      },
      {
        "sort": [ 13838435755002691584 ],
        "docvalue_fields": {
          "body": [ "he", "was", "an", "old", "man", "who", "fished", "alone", "in", "a", "skiff", "inthe", "gulf", "stream",
            "and", "he", "had", "gone", "eighty", "four", "days", "now", "without", "taking", "a", "fish" ],
          "rating": [ 3.5 ],
          "id": [ 1 ]
        }
      }
    ]
  }
}
""")

    def test_aggregate_terms(self, ram_index_numeric_fields):
        """terms aggregation on a fast text field returns buckets with doc counts."""
        index = ram_index_numeric_fields
        query = Query.all_query()
        agg_query = {
            "body_terms": {
                "terms": {
                    "field": "body",
                    "size": 5,
                }
            }
        }
        searcher = index.searcher()
        result = searcher.aggregate(query, agg_query)

        assert isinstance(result, dict)
        assert "body_terms" in result
        buckets = result["body_terms"]["buckets"]
        assert len(buckets) == 5  # capped by size=5
        # Every bucket must have a string key and an integer doc_count
        for bucket in buckets:
            assert isinstance(bucket["key"], str)
            assert isinstance(bucket["doc_count"], int)
            assert bucket["doc_count"] >= 1
        # Results are sorted by doc_count descending.
        counts = [b["doc_count"] for b in buckets]
        assert counts == sorted(counts, reverse=True)
        # "and" appears in both documents so it has the highest doc_count (2).
        # doc1's body has "inthe" as one token (no separate "the"), so "and" wins.
        top_keys = {b["key"] for b in buckets if b["doc_count"] == buckets[0]["doc_count"]}
        assert "and" in top_keys
        assert buckets[0]["doc_count"] == 2

    def test_aggregate_multi_terms(self, ram_index_numeric_fields):
        searcher = ram_index_numeric_fields.searcher()
        agg_query = {
            "pairs": {"multi_terms": {"terms": [{"field": "id"}, {"field": "rating"}]}}
        }
        result = searcher.aggregate(Query.all_query(), agg_query)
        buckets = sorted(result["pairs"]["buckets"], key=lambda b: b["key"])
        assert [(b["key"], b["doc_count"]) for b in buckets] == [
            ([1, 3.5], 1),
            ([2, 4.5], 1),
        ]

    @pytest.mark.parametrize(
        ("options", "expected"), [({}, 0.0), ({"none_if_no_match": True}, None)]
    )
    def test_aggregate_sum_with_no_match(
        self, ram_index_numeric_fields, options, expected
    ):
        index = ram_index_numeric_fields
        searcher = index.searcher()
        no_match = Query.term_query(index.schema, "id", 99)
        agg_query = {"total": {"sum": {"field": "rating", **options}}}
        result = searcher.aggregate(no_match, agg_query)
        assert result["total"]["value"] == expected

    def test_cardinality(self, ram_index_numeric_fields):
        index = ram_index_numeric_fields
        query = Query.all_query()
        searcher = index.searcher()

        # Test cardinality for rating field (has 2 unique values: 3.5 and 4.5)
        cardinality = searcher.cardinality(query, "rating")
        assert cardinality == 2.0

        # Test cardinality for id field (has 2 unique values: 1 and 2)
        cardinality = searcher.cardinality(query, "id")
        assert cardinality == 2.0

        # Test with a query that filters to one document
        single_doc_query = Query.term_query(index.schema, "id", 1)
        cardinality = searcher.cardinality(single_doc_query, "rating")
        assert cardinality == 1.0

        # Test cardinality on a text fast field - the body field contains
        # many unique tokens across both documents.
        cardinality = searcher.cardinality(query, "body")
        assert cardinality > 10

    def test_and_query_numeric_fields(self, ram_index_numeric_fields):
        index = ram_index_numeric_fields
        searcher = index.searcher()

        # 1 result
        float_query = index.parse_query("3.5", ["rating"])
        result = searcher.search(float_query)
        assert len(result.hits) == 1
        assert searcher.doc(result.hits[0][1])["rating"][0] == 3.5

        integer_query = index.parse_query("1", ["id"])
        result = searcher.search(integer_query)
        assert len(result.hits) == 1

        # 0 result
        integer_query = index.parse_query("10", ["id"])
        result = searcher.search(integer_query)
        assert len(result.hits) == 0

    def test_and_query_parser_default_fields(self, ram_index):
        query = ram_index.parse_query("winter", default_field_names=["title"])
        assert repr(query) == """Query(TermQuery(Term(field=0, type=Str, "winter")))"""

    def test_and_query_parser_default_fields_undefined(self, ram_index):
        query = ram_index.parse_query("winter")
        assert (
            repr(query)
            == """Query(BooleanQuery { subqueries: [(Should, TermQuery(Term(field=0, type=Str, "winter"))), (Should, TermQuery(Term(field=1, type=Str, "winter")))], minimum_number_should_match: 1 })"""
        ), repr(query)

    def test_parse_query_field_boosts(self, ram_index):
        query = ram_index.parse_query("winter", field_boosts={"title": 2.3})
        assert (
            repr(query)
            == """Query(BooleanQuery { subqueries: [(Should, Boost(query=TermQuery(Term(field=0, type=Str, "winter")), boost=2.3)), (Should, TermQuery(Term(field=1, type=Str, "winter")))], minimum_number_should_match: 1 })"""
        )

    def test_parse_query_fuzzy_fields(self, ram_index):
        query = ram_index.parse_query(
            "winter", fuzzy_fields={"title": (True, 1, False)}
        )
        assert (
            repr(query)
            == """Query(BooleanQuery { subqueries: [(Should, FuzzyTermQuery { term: Term(field=0, type=Str, "winter"), distance: 1, transposition_cost_one: false, prefix: true }), (Should, TermQuery(Term(field=1, type=Str, "winter")))], minimum_number_should_match: 1 })"""
        )

    def test_parse_query_none_boosts_and_fuzzy_fields(self, ram_index):
        query = ram_index.parse_query(
            "winter", field_boosts=None, fuzzy_fields=None
        )
        assert repr(query) == repr(ram_index.parse_query("winter"))

        query, errors = ram_index.parse_query_lenient(
            "winter", field_boosts=None, fuzzy_fields=None
        )
        assert errors == []
        assert repr(query) == repr(ram_index.parse_query("winter"))

    def test_parse_query_allow_regexes(self, ram_index):
        query = ram_index.parse_query("title:/(?:man|men)/", allow_regexes=True)
        result = ram_index.searcher().search(query, 10)
        assert len(result.hits) == 2
        _, doc_address = result.hits[0]
        searched_doc = ram_index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]
        _, doc_address = result.hits[1]
        searched_doc = ram_index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["Of Mice and Men"]

        with pytest.raises(
               ValueError, match="Unsupported query: Regex queries are not allowed."
          ):
          query = ram_index.parse_query("title:/(?:man|men)/")

    def test_query_errors(self, ram_index):
        index = ram_index
        # no "bod" field
        with pytest.raises(ValueError):
            index.parse_query("bod:men", ["title", "body"])

    def test_query_lenient(self, ram_index_numeric_fields):
        from tantivy import query_parser_error

        index = ram_index_numeric_fields

        query, errors = index.parse_query_lenient("rating:3.5")
        assert len(errors) == 0
        assert repr(query) == """Query(TermQuery(Term(field=1, type=F64, 3.5)))"""

        _, errors = index.parse_query_lenient("bod:men")
        assert len(errors) == 1
        assert isinstance(errors[0], query_parser_error.FieldDoesNotExistError)

        query, errors = index.parse_query_lenient(
            "body:'hello' AND id:<3.5 OR rating:'hi'"
        )
        assert len(errors) == 2
        assert isinstance(errors[0], query_parser_error.ExpectedIntError)
        assert isinstance(errors[1], query_parser_error.ExpectedFloatError)
        assert (
            repr(query)
            == """Query(BooleanQuery { subqueries: [(Should, BooleanQuery { subqueries: [(Must, TermQuery(Term(field=3, type=Str, "hello")))], minimum_number_should_match: 0 })], minimum_number_should_match: 1 })"""
        )

        query, errors = index.parse_query_lenient("title:/(?:man|men)/")
        assert len(errors) == 1
        assert isinstance(errors[0], query_parser_error.UnsupportedQueryError)

    def test_query_explain(self, ram_index):
        index: Index = ram_index
        # Search for something that will actually return results
        query: Query = index.parse_query(
            "title:sea OR body:fish", default_field_names=["title", "body"]
        )
        searcher: Searcher = index.searcher()
        result: SearchResult = searcher.search(query, 10)

        # Should have at least one result (The Old Man and the Sea)
        assert len(result.hits) > 0

        hit1_doc_address: DocAddress
        _, hit1_doc_address = result.hits[0]

        # Test the explain() method
        explanation = query.explain(searcher, hit1_doc_address)
        json_output = explanation.to_json()
        assert isinstance(json_output, str)
        assert len(json_output) > 0
        # The JSON should contain score information
        assert '"value"' in json_output or "value" in json_output

    @pytest.mark.parametrize("field, low_value, high_value", [
        pytest.param("u64_field", 0, 2, id="U64"),
        pytest.param("i64_field", -10, 5, id="I64"),
        pytest.param("f64_field", 1.5, 3.14, id="F64"),
        pytest.param("bool_field", False, True, id="Bool"),
        pytest.param("str_field", "apple", "cherry", id="Str"),
        pytest.param(
            "date_field",
            int(datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc).timestamp()) * 1_000_000_000,
            int(datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()) * 1_000_000_000,
            id="Date",
        ),
    ])
    def test_order_by_fast_field(self, index_with_order_fast_fields, field, low_value, high_value):
        searcher = index_with_order_fast_fields.searcher()
        query = index_with_order_fast_fields.parse_query("title", ["title"])

        result = searcher.search(query, 10, order_by_field=field)
        assert len(result.hits) == 2
        assert result.hits[0][0] == high_value
        assert result.hits[1][0] == low_value
        assert searcher.doc(result.hits[0][1])["title"] == ["high title"]
        assert searcher.doc(result.hits[1][1])["title"] == ["low title"]

        result = searcher.search(query, 10, order_by_field=field, order=tantivy.Order.Asc)
        assert len(result.hits) == 2
        assert result.hits[0][0] == low_value
        assert result.hits[1][0] == high_value
        assert searcher.doc(result.hits[0][1])["title"] == ["low title"]
        assert searcher.doc(result.hits[1][1])["title"] == ["high title"]


    def test_order_by_search_without_fast_field(self):
        schema = (
            SchemaBuilder()
            .add_unsigned_field("order")
            .add_text_field("title", stored=True)
            .build()
        )

        index = Index(schema)
        writer = index.writer()

        doc = Document()
        doc.add_unsigned("order", 0)
        doc.add_text("title", "Test title")

        query = index.parse_query("test")

        searcher = index.searcher()
        with pytest.raises(
            ValueError, match="not a fast field"
        ):
            searcher.search(query, 10, order_by_field="order")

    def test_date_index_roundtrip(self):
        schema = (
            SchemaBuilder()
            .add_date_field("date", stored=True, indexed=True)
            .add_text_field("title", stored=True)
            .build()
        )
        index = Index(schema)
        writer = index.writer()

        naive = datetime.datetime(2019, 8, 12, 13, 0, 0, 123456)
        ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
        aware = datetime.datetime(2019, 8, 12, 13, 0, 0, tzinfo=ist)

        doc = Document()
        doc.add_text("title", "naive")
        doc.add_date("date", naive)
        writer.add_document(doc)

        doc = Document()
        doc.add_text("title", "aware")
        doc.add_date("date", aware)
        writer.add_document(doc)

        writer.commit()
        index.reload()
        searcher = index.searcher()

        query = index.parse_query("naive OR aware", ["title"])
        hits = searcher.search(query, 10).hits
        by_title = {
            searcher.doc(addr)["title"][0]: searcher.doc(addr)["date"][0]
            for _, addr in hits
        }

        assert by_title["naive"] == naive.replace(
            tzinfo=datetime.timezone.utc
        )
        assert by_title["aware"] == datetime.datetime(
            2019, 8, 12, 7, 30, 0, tzinfo=datetime.timezone.utc
        )

    def test_with_merges(self):
        # This test is taken from tantivy's test suite:
        # https://github.com/quickwit-oss/tantivy/blob/42acd334f49d5ff7e4fe846b5c12198f24409b50/src/indexer/index_writer.rs#L1130
        schema = SchemaBuilder().add_text_field("text", stored=True).build()

        index = Index(schema)
        index.config_reader(reload_policy="Manual")

        writer = index.writer()

        for _ in range(100):
            doc = Document()
            doc.add_text("text", "a")

            writer.add_document(doc)

        writer.commit()

        for _ in range(100):
            doc = Document()
            doc.add_text("text", "a")

            writer.add_document(doc)

        # This should create 8 segments and trigger a merge.
        writer.commit()
        writer.wait_merging_threads()

        # Accessing the writer again should result in an error.
        with pytest.raises(RuntimeError):
            writer.wait_merging_threads()

        index.reload()

        query = index.parse_query("a")
        searcher = index.searcher()
        result = searcher.search(query, limit=500, count=True)
        assert result.count == 200

        assert searcher.num_segments < 8

    def test_doc_from_dict_numeric_validation(self):
        schema = (
            SchemaBuilder()
            .add_unsigned_field("unsigned")
            .add_integer_field("signed")
            .add_float_field("float")
            .build()
        )

        good = Document.from_dict(
            {"unsigned": 1000, "signed": -5, "float": 0.4},
            schema,
        )

        good = Document.from_dict(
            {"unsigned": 1000, "signed": -5, "float": 0.4},
            schema,
        )

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {"unsigned": -50, "signed": -5, "float": 0.4},
                schema,
            )

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {"unsigned": 1000, "signed": 50.4, "float": 0.4},
                schema,
            )

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {
                    "unsigned": 1000,
                    "signed": -5,
                    "float": "bad_string",
                },
                schema,
            )

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {
                    "unsigned": [1000, -50],
                    "signed": -5,
                    "float": 0.4,
                },
                schema,
            )

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {
                    "unsigned": 1000,
                    "signed": [-5, 150, -3.14],
                    "float": 0.4,
                },
                schema,
            )

    def test_doc_from_dict_bytes_validation(self):
        schema = SchemaBuilder().add_bytes_field("bytes").build()

        good = Document.from_dict({"bytes": b"hello"}, schema)
        good = Document.from_dict({"bytes": [[1, 2, 3], [4, 5, 6]]}, schema)
        good = Document.from_dict({"bytes": [1, 2, 3]}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"bytes": [1, 2, 256]}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"bytes": "hello"}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"bytes": [1024, "there"]}, schema)

    def test_doc_from_dict_ip_addr_validation(self):
        schema = SchemaBuilder().add_ip_addr_field("ip").build()

        good = Document.from_dict({"ip": "127.0.0.1"}, schema)
        good = Document.from_dict({"ip": "::1"}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"ip": 12309812348}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"ip": "256.100.0.1"}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {"ip": "1234:5678:9ABC:DEF0:1234:5678:9ABC:DEF0:1234"}, schema
            )

        with pytest.raises(ValueError):
            bad = Document.from_dict(
                {"ip": "1234:5678:9ABC:DEF0:1234:5678:9ABC:GHIJ"}, schema
            )

    def test_doc_from_dict_json_validation(self):
        # Test implicit JSON
        good = Document.from_dict({"dict": {"hello": "world"}})

        schema = SchemaBuilder().add_json_field("json").build()

        good = Document.from_dict({"json": {}}, schema)
        good = Document.from_dict({"json": {"hello": "world"}}, schema)
        good = Document.from_dict(
            {"nested": {"hello": ["world", "!"]}, "numbers": [1, 2, 3]}, schema
        )

        list_of_jsons = [
            {"hello": "world"},
            {"nested": {"hello": ["world", "!"]}, "numbers": [1, 2, 3]},
        ]
        good = Document.from_dict({"json": list_of_jsons}, schema)

        good = Document.from_dict({"json": json.dumps(list_of_jsons[1])}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"json": 123}, schema)

        with pytest.raises(ValueError):
            bad = Document.from_dict({"json": "hello"}, schema)

    def test_search_result_eq(self, ram_index, spanish_index):
        eng_index = ram_index
        eng_query = eng_index.parse_query("sea whale", ["title", "body"])

        esp_index = spanish_index
        esp_query = esp_index.parse_query("vieja", ["title", "body"])

        eng_result1 = eng_index.searcher().search(eng_query, 10)
        eng_result2 = eng_index.searcher().search(eng_query, 10)
        esp_result = esp_index.searcher().search(esp_query, 10)

        assert eng_result1 == eng_result2
        assert eng_result1 != esp_result
        assert eng_result2 != esp_result

    def test_search_result_pickle(self, ram_index):
        index = ram_index
        query = index.parse_query("sea whale", ["title", "body"])

        orig = index.searcher().search(query, 10)
        pickled = pickle.loads(pickle.dumps(orig))

        assert orig == pickled

    def test_delete_all_documents(self, ram_index):
        index = ram_index
        writer = index.writer()
        writer.delete_all_documents()
        writer.commit()

        index.reload()
        query = index.parse_query("sea whale", ["title", "body"])
        result = index.searcher().search(query, 10)

        assert len(result.hits) == 0

    def test_index_writer_context_block(self, schema):
        index = Index(schema)
        with index.writer() as writer:
            writer.add_document(
                Document(
                    doc_id=1,
                    title=["The Old Man and the Sea"],
                    body=[
                        """He was an old man who fished alone in a skiff in the Gulf Stream and he had gone eighty-four days now without taking a fish."""
                    ],
                )
            )

        index.reload()
        result = index.searcher().search(Query.all_query())
        assert len(result.hits) == 1

    def test_simple_search_facet(self):
        schema = (
            tantivy.SchemaBuilder()
            .add_text_field("title", stored=True)
            .add_facet_field("category")
        )
        index = Index(schema.build())
        writer = index.writer(15_000_000, 1)
        doc = Document()
        doc.add_text("title", "Book about whales")
        doc.add_facet(
            "category",
            tantivy.Facet.from_string("/books/fiction")
        )
        with writer:
            writer.add_document(doc)

        index.reload()

        query = index.parse_query("+category:/books")
        result = index.searcher().search(query, 10)

        query = index.parse_query("about", ["title"])
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1


class TestUpdateClass(object):
    def test_delete_update(self, ram_index):
        query = ram_index.parse_query("Frankenstein", ["title"])
        result = ram_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        writer = ram_index.writer()

        with pytest.raises(ValueError):
            writer.delete_documents_by_term("fake_field", "frankenstein")

        with pytest.raises(ValueError):
            writer.delete_documents_by_term("title", b"frankenstein")

        writer.delete_documents_by_term("title", "frankenstein")
        writer.commit()
        ram_index.reload()

        result = ram_index.searcher().search(query)
        assert len(result.hits) == 0

    @pytest.mark.parametrize(
        "field, value",
        [
            ("iid", 7),
            ("uid", 7),
            ("score", 2.0),
            ("score", 2),
            ("ip", "10.0.0.1"),
        ],
    )
    def test_delete_documents_by_term_typed_fields(self, field, value):
        schema = (
            SchemaBuilder()
            .add_integer_field("iid", indexed=True)
            .add_unsigned_field("uid", indexed=True, stored=True)
            .add_float_field("score", indexed=True)
            .add_ip_addr_field("ip", indexed=True)
            .build()
        )
        index = Index(schema)
        writer = index.writer(15_000_000, 1)
        writer.add_document(
            Document.from_dict(
                {"iid": 7, "uid": 7, "score": 2.0, "ip": "10.0.0.1"}, schema
            )
        )
        # Encoding 7 and 2 as signed integers would match this document's
        # unsigned ID (sign bit flipped) and float (bit pattern 2), respectively.
        other_uid = 2**63 + 7
        writer.add_document(
            Document.from_dict(
                {"iid": 8, "uid": other_uid, "score": 1e-323, "ip": "10.0.0.2"}, schema
            )
        )
        writer.commit()

        writer.delete_documents_by_term(field, value)
        writer.commit()
        index.reload()
        searcher = index.searcher()
        assert searcher.num_docs == 1
        [(_, address)] = searcher.search(Query.all_query()).hits
        assert searcher.doc(address).get_first("uid") == other_uid

    @pytest.mark.parametrize(
        "field, value",
        [("uid", -1), ("uid", "seven"), ("ip", "invalid")],
    )
    def test_delete_documents_by_term_invalid_value(self, field, value):
        schema = (
            SchemaBuilder()
            .add_unsigned_field("uid", indexed=True)
            .add_ip_addr_field("ip", indexed=True)
            .build()
        )
        index = Index(schema)
        writer = index.writer(15_000_000, 1)
        with pytest.raises(ValueError, match=field):
            writer.delete_documents_by_term(field, value)


class TestFromDiskClass(object):
    def test_opens_from_dir_invalid_schema(self, dir_index):
        invalid_schema = SchemaBuilder().add_text_field("🐱").build()
        index_dir, _ = dir_index
        with pytest.raises(ValueError):
            Index(invalid_schema, str(index_dir), reuse=True)

    def test_opens_from_dir(self, dir_index):
        index_dir, _ = dir_index

        index = Index(build_schema(), str(index_dir), reuse=True)
        assert index.searcher().num_docs == 3

    def test_reads_and_writes_zstd_docstore(self, dir_index):
        index_dir, _ = dir_index
        meta_path = index_dir / "meta.json"
        meta = json.loads(meta_path.read_text("utf-8"))
        meta["index_settings"]["docstore_compression"] = "zstd"
        meta_path.write_text(json.dumps(meta), "utf-8")

        index = Index(build_schema(), str(index_dir), reuse=True)
        writer = index.writer(15_000_000, 1)
        writer.add_document(Document(title="Moby Dick", body="Call me Ishmael."))
        writer.commit()
        writer.wait_merging_threads()
        index.reload()

        searcher = index.searcher()
        assert searcher.num_docs == 4
        for title in ["Moby Dick", "Frankenstein"]:
            query = index.parse_query(f'"{title}"', ["title"])
            ((_, address),) = searcher.search(query, 1).hits
            assert searcher.doc(address)["title"][0] == title

        meta = json.loads(meta_path.read_text("utf-8"))
        assert meta["index_settings"]["docstore_compression"] == "zstd"

    def test_is_compatible_for_current_index(self, dir_index):
        index_dir, _ = dir_index

        assert Index.is_compatible(str(index_dir)) is True

    def test_is_compatible_raises_for_missing_index(self, tmp_path):
        with pytest.raises(ValueError):
            Index.is_compatible(str(tmp_path / "does-not-exist"))

    def test_create_readers(self):
        # not sure what is the point of this test.
        idx = Index(build_schema())
        idx.config_reader("Manual", 4)
        assert idx.searcher().num_docs == 0
        # by default this is manual mode
        writer = idx.writer(30000000, 1)
        writer.add_document(Document(title="mytitle", body="mybody"))
        writer.commit()
        assert idx.searcher().num_docs == 0
        # Manual is the default setting.
        # In this case, change are reflected only when
        # the index is manually reloaded.
        idx.reload()
        assert idx.searcher().num_docs == 1
        idx.config_reader("OnCommit", 4)
        writer.add_document(Document(title="mytitle2", body="mybody2"))
        writer.commit()
        import time

        for i in range(50):
            # The index should be automatically reloaded.
            # Wait for at most 5s for it to happen.
            time.sleep(0.1)
            if idx.searcher().num_docs == 2:
                return
        assert False


class TestSearcher(object):
    def test_searcher_repr(self, ram_index, ram_index_numeric_fields):
        assert repr(ram_index.searcher()) == "Searcher(num_docs=3, num_segments=1)"
        assert (
            repr(ram_index_numeric_fields.searcher())
            == "Searcher(num_docs=2, num_segments=1)"
        )


class TestDocument(object):
    def test_document(self):
        doc = tantivy.Document(name="Bill", reference=[1, 2])
        assert doc["reference"] == [1, 2]
        assert doc["name"] == ["Bill"]
        assert doc.get_first("name") == "Bill"
        assert doc.get_first("reference") == 1
        assert doc.to_dict() == {"name": ["Bill"], "reference": [1, 2]}

    def test_document_with_date(self):
        date = datetime.datetime(2019, 8, 12, 13, 0, 0)
        doc = tantivy.Document(name="Bill", date=date)
        assert doc["date"][0] == date.replace(tzinfo=datetime.timezone.utc)

    def test_document_with_aware_date(self):
        eastern = datetime.timezone(datetime.timedelta(hours=-5))
        date = datetime.datetime(2019, 8, 12, 13, 0, 0, tzinfo=eastern)
        doc = tantivy.Document(name="Bill", date=date)
        assert doc["date"][0] == date.astimezone(datetime.timezone.utc)

    def test_document_with_offset_date_normalizes_to_utc(self):
        ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
        date = datetime.datetime(2019, 8, 12, 13, 0, 0, tzinfo=ist)
        doc = tantivy.Document(name="Bill", date=date)
        expected = datetime.datetime(
            2019, 8, 12, 7, 30, 0, tzinfo=datetime.timezone.utc
        )
        assert doc["date"][0] == expected

    def test_document_date_microseconds_preserved(self):
        date = datetime.datetime(2019, 8, 12, 13, 0, 0, 123456)
        doc = tantivy.Document(name="Bill", date=date)
        assert doc["date"][0] == date.replace(tzinfo=datetime.timezone.utc)

    def test_document_repr(self):
        doc = tantivy.Document(name="Bill", reference=[1, 2])
        assert repr(doc) == "Document(name=[Bill],reference=[1,2])"

    def test_document_repr_utf8(self):
        doc = tantivy.Document(name="野菜食べないとやばい", reference=[1, 2])
        assert repr(doc) == "Document(name=[野菜食べないとやばい],reference=[1,2])"

    def test_document_with_facet(self):
        doc = tantivy.Document()
        facet = tantivy.Facet.from_string("/europe/france")
        doc.add_facet("facet", facet)
        assert doc["facet"][0].to_path() == ["europe", "france"]
        doc = tantivy.Document()
        facet = tantivy.Facet.from_string("/asia\\/oceania/fiji")
        doc.add_facet("facet", facet)
        assert doc["facet"][0].to_path() == ["asia/oceania", "fiji"]
        assert doc["facet"][0].to_path_str() == "/asia\\/oceania/fiji"
        assert repr(doc["facet"][0]) == "Facet(/asia\\/oceania/fiji)"
        doc = tantivy.Document(facet=facet)
        assert doc["facet"][0].to_path() == ["asia/oceania", "fiji"]

    def test_document_eq(self):
        doc1 = tantivy.Document(name="Bill", reference=[1, 2])
        doc2 = tantivy.Document.from_dict({"name": "Bill", "reference": [1, 2]})
        doc3 = tantivy.Document(name="Bob", reference=[3, 4])

        assert doc1 == doc2
        assert doc1 != doc3
        assert doc2 != doc3

    def test_document_copy(self):
        doc1 = tantivy.Document(name="Bill", reference=[1, 2])
        doc2 = copy.copy(doc1)
        doc3 = copy.deepcopy(doc2)

        assert doc1 == doc2
        assert doc1 == doc3
        assert doc2 == doc3

    def test_document_pickle(self):
        orig = Document()
        orig.add_unsigned("unsigned", 1)
        orig.add_integer("integer", 5)
        orig.add_float("float", 1.0)
        orig.add_date("birth", datetime.datetime(2019, 8, 12, 13, 0, 5))
        orig.add_text("title", "hello world!")
        orig.add_json("json", '{"a": 1, "b": 2}')
        orig.add_bytes("bytes", b"abc")

        facet = tantivy.Facet.from_string("/europe/france")
        orig.add_facet("facet", facet)

        pickled = pickle.loads(pickle.dumps(orig))

        assert orig == pickled


def _doc_with_add_json(attrs):
    doc = Document()
    doc.add_json("attrs", attrs)
    return doc


# Each way to add a JSON object to the "attrs" field of a document.
JSON_DOC_MAKERS = [
    pytest.param(
        lambda schema, attrs: _doc_with_add_json(attrs),
        id="add_json-dict",
    ),
    pytest.param(
        lambda schema, attrs: _doc_with_add_json(json.dumps(attrs)),
        id="add_json-str",
    ),
    pytest.param(
        lambda schema, attrs: Document(attrs=attrs),
        id="constructor-dict",
    ),
    pytest.param(
        lambda schema, attrs: Document.from_dict({"attrs": attrs}, schema),
        id="from_dict-schema-dict",
    ),
    pytest.param(
        lambda schema, attrs: Document.from_dict({"attrs": json.dumps(attrs)}, schema),
        id="from_dict-schema-str",
    ),
]

# The makers that take a Python dict. JSON text can not hold NaN or inf.
JSON_DICT_DOC_MAKERS = [p for p in JSON_DOC_MAKERS if p.id.endswith("-dict")]


class TestJsonField:
    def test_query_from_json_field(self):
        schema = (
            SchemaBuilder()
            .add_json_field(
                "attributes",
                stored=True,
                tokenizer_name="default",
                index_option="position",
            )
            .build()
        )

        index = Index(schema)

        writer = index.writer()

        doc = Document()
        doc.add_json(
            "attributes",
            """{
                "order":1.1,
                "target": "submit-button",
                "cart": {"product_id": 103},
                "description": "the best vacuum cleaner ever"
            }""",
        )

        writer.add_document(doc)

        doc = Document()
        doc.add_json(
            "attributes",
            {
                "order": 1.2,
                "target": "submit-button",
                "cart": {"product_id": 133},
                "description": "das keyboard",
            },
        )

        writer.add_document(doc)

        writer.commit()
        index.reload()

        query = index.parse_query("target:submit-button", ["attributes"])
        result = index.searcher().search(query, 2)
        assert len(result.hits) == 2

        query = index.parse_query("target:submit", ["attributes"])
        result = index.searcher().search(query, 2)
        assert len(result.hits) == 2

        query = index.parse_query("order:1.1", ["attributes"])
        result = index.searcher().search(query, 2)
        assert len(result.hits) == 1

        # query = index.parse_query_for_attributes("cart.product_id:103")
        # result = index.searcher().search(query, 1)
        # assert len(result.hits) == 1

        # query = index.parse_query_for_attributes(
        #     "target:submit-button AND cart.product_id:133"
        # )
        # result = index.searcher().search(query, 2)
        # assert len(result.hits) == 1

    def test_json_field_expand_dots_enabled(self):
        # Without expand_dots, a literal "." in a JSON key is NOT treated as
        # a path separator - querying it as a path must fail to match, and
        # the literal key must be reachable only via an escaped dot.
        plain_schema = SchemaBuilder().add_json_field("attrs", stored=True).build()
        plain_index = Index(plain_schema)
        writer = plain_index.writer()
        doc = Document()
        doc.add_json("attrs", {"a.b": "hello"})
        writer.add_document(doc)
        writer.commit()
        plain_index.reload()

        query = plain_index.parse_query("attrs.a.b:hello", ["attrs"])
        result = plain_index.searcher().search(query, 10)
        assert len(result.hits) == 0

        escaped_query = plain_index.parse_query(r"attrs.a\.b:hello", ["attrs"])
        result = plain_index.searcher().search(escaped_query, 10)
        assert len(result.hits) == 1

        # With expand_dots enabled, the same flat key "a.b" is treated as a
        # nested path a -> b, so the unescaped dotted query now matches.
        expand_schema = (
            SchemaBuilder()
            .add_json_field("attrs", stored=True, expand_dots_enabled=True)
            .build()
        )
        expand_index = Index(expand_schema)
        writer = expand_index.writer()
        doc = Document()
        doc.add_json("attrs", {"a.b": "hello"})
        writer.add_document(doc)
        writer.commit()
        expand_index.reload()

        query = expand_index.parse_query("attrs.a.b:hello", ["attrs"])
        result = expand_index.searcher().search(query, 10)
        assert len(result.hits) == 1

    @pytest.mark.parametrize("make_doc", JSON_DOC_MAKERS)
    def test_json_field_date_string_is_indexed_as_date(self, make_doc):
        # All document APIs must index an RFC3339 string in a JSON field as
        # a date, the same as tantivy and `parse_query`.
        schema = SchemaBuilder().add_json_field("attrs", stored=True).build()
        index = Index(schema)
        writer = index.writer()
        writer.add_document(make_doc(schema, {"ts": "2021-01-01T00:00:00Z"}))
        writer.commit()
        index.reload()
        searcher = index.searcher()

        date_query = index.parse_query('attrs.ts:"2021-01-01T00:00:00Z"', ["attrs"])
        assert len(searcher.search(date_query, 10).hits) == 1

        text_query = index.parse_query("attrs.ts:2021", ["attrs"])
        assert len(searcher.search(text_query, 10).hits) == 0

        stored = searcher.doc(searcher.search(date_query, 10).hits[0][1])
        assert stored["attrs"][0]["ts"] == datetime.datetime(
            2021, 1, 1, tzinfo=datetime.timezone.utc
        )

    @pytest.mark.parametrize("make_doc", JSON_DOC_MAKERS)
    def test_json_field_nested_date_string_is_normalized_to_utc(self, make_doc):
        schema = SchemaBuilder().add_json_field("attrs", stored=True).build()
        index = Index(schema)
        writer = index.writer()
        attrs = {"k": {"a": ["2021-01-01T00:00:00+02:00", "x"]}}
        writer.add_document(make_doc(schema, attrs))
        writer.commit()
        index.reload()
        searcher = index.searcher()

        date_query = index.parse_query('attrs.k.a:"2020-12-31T22:00:00Z"', ["attrs"])
        hits = searcher.search(date_query, 10).hits
        assert len(hits) == 1

        stored = searcher.doc(hits[0][1])
        assert stored["attrs"][0] == {
            "k": {
                "a": [
                    datetime.datetime(2020, 12, 31, 22, tzinfo=datetime.timezone.utc),
                    "x",
                ]
            }
        }

    @pytest.mark.parametrize("make_doc", JSON_DICT_DOC_MAKERS)
    @pytest.mark.parametrize("number", [float("nan"), float("inf"), float("-inf")])
    def test_json_field_non_finite_float_becomes_null(self, make_doc, number):
        # JSON has no NaN or inf, so all document APIs store them as null.
        schema = SchemaBuilder().add_json_field("attrs", stored=True).build()
        doc = make_doc(schema, {"k": number})
        assert doc.to_dict() == {"attrs": [{"k": None}]}

    @pytest.mark.parametrize("make_doc", JSON_DOC_MAKERS)
    def test_json_field_date_string_survives_pickle(self, make_doc):
        # Pickle stores the date as a date. Before, the constructor indexed
        # the string as text, so the unpickled document was not equal.
        schema = SchemaBuilder().add_json_field("attrs", stored=True).build()
        doc = make_doc(schema, {"ts": "2021-01-01T00:00:00Z"})
        assert pickle.loads(pickle.dumps(doc)) == doc


class TestJsonPathTermQueries:
    @pytest.fixture
    def json_index(self):
        schema = (
            SchemaBuilder()
            .add_json_field("attrs", stored=True)
            .add_text_field("title", stored=True)
            .build()
        )
        index = Index(schema)
        writer = index.writer()

        doc1 = Document()
        doc1.add_json(
            "attrs",
            {
                "user": "alice",
                "count": 5,
                "flag": True,
                "deep": {"k": "v"},
                "description": "the best vacuum cleaner ever",
                "note": "version 5 released",
                "code": "5",
                "big": 18446744073709551000,
                "neg": -5,
                "min": -9223372036854775808,
                "umax": 18446744073709551615,
                "ts": "2021-01-01T00:00:00.500Z",
                "score": 3.5,
            },
        )
        doc1.add_text("title", "alpha")
        writer.add_document(doc1)

        doc2 = Document()
        doc2.add_json(
            "attrs",
            {
                "user": "bob",
                "count": 7,
                "flag": False,
                "deep": {"k": "w"},
                "description": "a mediocre toaster",
            },
        )
        doc2.add_text("title", "beta")
        writer.add_document(doc2)

        writer.commit()
        index.reload()
        return index

    def test_term_query_json_subpath(self, json_index):
        query = Query.term_query(json_index.schema, "attrs.user", "alice")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(json_index.schema, "attrs.user", "bob")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(json_index.schema, "attrs.user", "carol")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_term_query_nested_json_subpath(self, json_index):
        query = Query.term_query(json_index.schema, "attrs.deep.k", "v")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_term_query_typed_values(self, json_index):
        # int matches the indexed numeric leaf
        query = Query.term_query(json_index.schema, "attrs.count", 5)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # ... and does not match a document with a different numeric value
        query = Query.term_query(json_index.schema, "attrs.count", 6)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # a str is always the literal string, never reinterpreted as a
        # number, so "5" does not match the integer leaf 5
        query = Query.term_query(json_index.schema, "attrs.count", "5")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # bool
        query = Query.term_query(json_index.schema, "attrs.flag", True)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(json_index.schema, "attrs.flag", False)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_term_query_json_subpath_float_whole_number_folding(self, json_index):
        # A whole-number float must normalize to the same int representation
        # the JSON indexer folds it to on write, or it can never match the
        # integer leaf actually stored.
        query = Query.term_query(json_index.schema, "attrs.count", 5.0)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(json_index.schema, "attrs.count", 6.0)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_term_query_json_subpath_fractional_float(self, json_index):
        # A non-whole float is kept as a fast f64 value, matching a fractional
        # JSON leaf exactly.
        query = Query.term_query(json_index.schema, "attrs.score", 3.5)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(json_index.schema, "attrs.score", 3.6)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_term_query_json_subpath_non_finite_float(self, json_index):
        # tantivy's JSON indexer silently drops a non-finite float leaf --
        # never writing a term for it -- so a term built from one here could
        # never match anything indexed. This must raise rather than silently
        # building an unmatchable term.
        with pytest.raises(ValueError):
            Query.term_query(json_index.schema, "attrs.count", float("nan"))

        with pytest.raises(ValueError):
            Query.term_query(json_index.schema, "attrs.count", float("inf"))

        with pytest.raises(ValueError):
            Query.term_query(json_index.schema, "attrs.count", float("-inf"))

    def test_term_query_json_subpath_date_python_datetime(self, json_index):
        # The indexed value is truncated to whole-second precision by
        # tantivy's JSON indexer, so a Python datetime with sub-second
        # precision must be truncated the same way when building the term,
        # or it can never match what's actually stored.
        value = datetime.datetime(
            2021, 1, 1, 0, 0, 0, 500000, tzinfo=datetime.timezone.utc
        )
        query = Query.term_query(json_index.schema, "attrs.ts", value)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_term_query_json_subpath_date_rfc3339_string_is_text(self, json_index):
        # A str is always literal text, even when it looks like an RFC3339
        # date, so it does not match the date leaf added via add_json.
        query = Query.term_query(
            json_index.schema, "attrs.ts", "2021-01-01T00:00:00.500Z"
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_phrase_query_json_subpath(self, json_index):
        query = Query.phrase_query(
            json_index.schema, "attrs.description", ["best", "vacuum"]
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.phrase_query(
            json_index.schema, "attrs.description", ["vacuum", "best"]
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_phrase_query_json_subpath_numeric_looking_word(self, json_index):
        # A phrase word is always text, even when it looks like a number: it
        # has to match the tokenized text posting, not a typed fast value.
        query = Query.phrase_query(
            json_index.schema, "attrs.note", ["version", "5"]
        )
        term_hits = {
            addr.doc for _, addr in json_index.searcher().search(query, 10).hits
        }
        assert len(term_hits) == 1

        parsed_q = json_index.parse_query('attrs.note:"version 5"', ["attrs"])
        parsed_hits = {
            addr.doc
            for _, addr in json_index.searcher().search(parsed_q, 10).hits
        }
        assert term_hits == parsed_hits

    def test_phrase_prefix_query_json_subpath(self, json_index):
        query = Query.phrase_prefix_query(
            json_index.schema, "attrs.description", ["best", "vac"]
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.phrase_prefix_query(
            json_index.schema, "attrs.description", ["best", "toa"]
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_term_set_query_json_subpath(self, json_index):
        query = Query.term_set_query(
            json_index.schema, "attrs.user", ["alice", "carol"]
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_set_query(
            json_index.schema, "attrs.user", ["alice", "bob"]
        )
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 2

    def test_term_query_json_string_leaf_looking_numeric(self, json_index):
        # A str is the literal string, so "5" matches the string leaf "5"
        # and the int 5 does not.
        query = Query.term_query(json_index.schema, "attrs.code", "5")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(json_index.schema, "attrs.code", 5)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

        parsed_q = json_index.parse_query("attrs.code:5", ["attrs"])
        result = json_index.searcher().search(parsed_q, 10)
        assert len(result.hits) == 1

    def test_term_query_json_subpath_large_u64(self, json_index):
        # An int above i64::MAX but within u64 must not be routed through f64
        # (which would round it) -- the JSON indexer stores it as u64.
        value = 18446744073709551000
        query = Query.term_query(json_index.schema, "attrs.big", value)
        term_hits = {
            addr.doc for _, addr in json_index.searcher().search(query, 10).hits
        }
        assert len(term_hits) == 1

        parsed_q = json_index.parse_query(f"attrs.big:{value}", ["attrs"])
        parsed_hits = {
            addr.doc
            for _, addr in json_index.searcher().search(parsed_q, 10).hits
        }
        assert term_hits == parsed_hits

    @pytest.mark.parametrize(
        "field, value", [("attrs.neg", -5), ("attrs.min", -(2**63))]
    )
    def test_term_query_json_subpath_negative_int(
        self, json_index, field, value
    ):
        query = Query.term_query(json_index.schema, field, value)
        term_hits = {
            addr.doc for _, addr in json_index.searcher().search(query, 10).hits
        }
        assert len(term_hits) == 1

        parsed_q = json_index.parse_query(f"{field}:{value}", ["attrs"])
        parsed_hits = {
            addr.doc
            for _, addr in json_index.searcher().search(parsed_q, 10).hits
        }
        assert term_hits == parsed_hits

    @pytest.mark.parametrize("field, value", [("attrs.umax", 2**64 - 1)])
    def test_term_query_json_subpath_u64_max(self, json_index, field, value):
        query = Query.term_query(json_index.schema, field, value)
        assert len(json_index.searcher().search(query, 10).hits) == 1
        assert json_index.searcher().doc_freq(field, value) == 1

    @pytest.mark.parametrize(
        "field, value",
        [("attrs.min", -(2**63) - 1), ("attrs.umax", 2**64)],
    )
    def test_json_subpath_out_of_range_int_rejected(
        self, json_index, field, value
    ):
        # Ints outside [i64::MIN, u64::MAX] must not be rounded through f64,
        # which would match the neighbouring indexed integer.
        with pytest.raises(ValueError, match="outside the supported range"):
            Query.term_query(json_index.schema, field, value)
        with pytest.raises(ValueError, match="outside the supported range"):
            Query.term_set_query(json_index.schema, field, [value])
        with pytest.raises(ValueError, match="outside the supported range"):
            json_index.searcher().doc_freq(field, value)

    def test_term_query_exact_name_precedence(self):
        # A real field literally named "a.b" must win over splitting "a.b"
        # into JSON field "a" with json_path "b".
        schema = (
            SchemaBuilder()
            .add_text_field("a.b", stored=True)
            .add_json_field("a", stored=True)
            .build()
        )
        index = Index(schema)
        writer = index.writer()

        doc = Document()
        # Single-token values, deliberately without punctuation: the default
        # tokenizer would otherwise split a hyphenated value like
        # "literal-value" into several terms, which is irrelevant to what
        # this test checks (field resolution) and would make the assertions
        # below fail for an unrelated reason.
        doc.add_text("a.b", "literalvalue")
        doc.add_json("a", {"b": "jsonvalue"})
        writer.add_document(doc)
        writer.commit()
        index.reload()

        query = Query.term_query(schema, "a.b", "literalvalue")
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.term_query(schema, "a.b", "jsonvalue")
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_term_query_unknown_root_raises(self, json_index):
        with pytest.raises(ValueError):
            Query.term_query(json_index.schema, "nope.user", "alice")

    def test_term_query_path_on_non_json_field_raises(self, json_index):
        with pytest.raises(ValueError, match="`title` is not a JSON field"):
            Query.term_query(json_index.schema, "title.user", "alice")

    def test_term_query_json_subpath_case_sensitive(self, json_index):
        # the indexed text is lowercased by the default tokenizer and
        # term_query does not tokenize
        query = Query.term_query(json_index.schema, "attrs.user", "Alice")
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 0

    @pytest.mark.parametrize("method", ["phrase_query", "phrase_prefix_query"])
    def test_phrase_json_subpath_non_str_word_raises(self, json_index, method):
        with pytest.raises(ValueError):
            getattr(Query, method)(
                json_index.schema, "attrs.note", ["version", 5]
            )

    @pytest.mark.parametrize("word", [(0, 5), (0, True)])
    @pytest.mark.parametrize("method", ["phrase_query", "phrase_prefix_query"])
    def test_phrase_json_subpath_non_str_tuple_word_raises(
        self, json_index, method, word
    ):
        with pytest.raises(ValueError):
            getattr(Query, method)(
                json_index.schema, "attrs.note", [(0, "version"), word]
            )

    def test_fuzzy_term_query_json_subpath_non_str_raises(self, json_index):
        # `text` is typed as str, so a non-str is rejected at argument
        # extraction with a TypeError rather than by make_text_term.
        with pytest.raises(TypeError):
            Query.fuzzy_term_query(json_index.schema, "attrs.count", 5)

    def test_term_query_json_subpath_matches_parse_query(self, json_index):
        cases = [
            ("attrs.user", "alice", "attrs.user:alice"),
            ("attrs.deep.k", "v", "attrs.deep.k:v"),
            ("attrs.count", 5, "attrs.count:5"),
            (
                "attrs.ts",
                datetime.datetime(
                    2021, 1, 1, 0, 0, 0, 500000, tzinfo=datetime.timezone.utc
                ),
                'attrs.ts:"2021-01-01T00:00:00.500Z"',
            ),
        ]
        for field_name, value, query_str in cases:
            term_q = Query.term_query(json_index.schema, field_name, value)
            parsed_q = json_index.parse_query(query_str, ["attrs"])
            term_hits = {
                addr.doc for _, addr in json_index.searcher().search(term_q, 10).hits
            }
            parsed_hits = {
                addr.doc for _, addr in json_index.searcher().search(parsed_q, 10).hits
            }
            assert term_hits == parsed_hits, query_str

    def test_doc_freq_json_subpath(self, json_index):
        searcher = json_index.searcher()
        assert searcher.doc_freq("attrs.user", "alice") == 1
        assert searcher.doc_freq("attrs.user", "carol") == 0

    def test_term_query_json_subpath_expand_dots_enabled(self):
        # A literal "." in a JSON key is only treated as a nested path
        # separator by term_query when expand_dots_enabled is set on the
        # field -- this exercises that option through term_query itself,
        # not just through the string query parser.
        plain_schema = (
            SchemaBuilder().add_json_field("attrs", stored=True).build()
        )
        plain_index = Index(plain_schema)
        writer = plain_index.writer()
        doc = Document()
        doc.add_json("attrs", {"a.b": "hello"})
        writer.add_document(doc)
        writer.commit()
        plain_index.reload()

        query = Query.term_query(plain_index.schema, "attrs.a.b", "hello")
        result = plain_index.searcher().search(query, 10)
        assert len(result.hits) == 0

        expand_schema = (
            SchemaBuilder()
            .add_json_field("attrs", stored=True, expand_dots_enabled=True)
            .build()
        )
        expand_index = Index(expand_schema)
        writer = expand_index.writer()
        doc = Document()
        doc.add_json("attrs", {"a.b": "hello"})
        writer.add_document(doc)
        writer.commit()
        expand_index.reload()

        query = Query.term_query(expand_index.schema, "attrs.a.b", "hello")
        result = expand_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # an escaped dot addresses the flat key "a.b" without expand_dots
        query = Query.term_query(plain_index.schema, "attrs.a\\.b", "hello")
        result = plain_index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_fuzzy_term_query_json_subpath(self, json_index):
        # tantivy's FuzzyTermQuery already handles json-path terms natively;
        # this only needs to confirm the binding passes such a term through.
        query = Query.fuzzy_term_query(json_index.schema, "attrs.user", "alicee", distance=1)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_fuzzy_term_query_json_subpath_numeric_looking_text(self, json_index):
        # a JSON string leaf that looks numeric ("code": "5") is matched as
        # text, since a str is never converted to a typed value.
        query = Query.fuzzy_term_query(json_index.schema, "attrs.code", "5", distance=1)
        result = json_index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # "6" is one edit away from the indexed "5": it matches with
        # distance=1 but not with distance=0, which proves the match is fuzzy
        query = Query.fuzzy_term_query(json_index.schema, "attrs.code", "6", distance=1)
        assert len(json_index.searcher().search(query, 10).hits) == 1

        query = Query.fuzzy_term_query(json_index.schema, "attrs.code", "6", distance=0)
        assert len(json_index.searcher().search(query, 10).hits) == 0


@pytest.mark.parametrize("bytes_kwarg", [True, False])
@pytest.mark.parametrize(
    "bytes_payload",
    [
        b"abc",
        bytearray(b"abc"),
        memoryview(b"abc"),
        BytesIO(b"abc").read(),
        BytesIO(b"abc").getbuffer(),
    ],
)
def test_bytes(bytes_kwarg, bytes_payload):
    schema = SchemaBuilder().add_bytes_field("embedding").build()
    index = Index(schema)
    writer = index.writer()

    if bytes_kwarg:
        doc = Document(id=1, embedding=bytes_payload)
    else:
        doc = Document(id=1)
        doc.add_bytes("embedding", bytes_payload)

    writer.add_document(doc)
    writer.commit()
    index.reload()


def test_bytes_term_query():
    schema = (
        SchemaBuilder()
        .add_bytes_field("data", indexed=True)
        .build()
    )
    index = Index(schema)
    writer = index.writer()

    doc1 = Document(data=b"\x01\x02\x03")
    doc2 = Document(data=b"\x04\x05\x06")
    writer.add_document(doc1)
    writer.add_document(doc2)
    writer.commit()
    index.reload()

    query = Query.term_query(schema, "data", b"\x01\x02\x03")
    result = index.searcher().search(query, 10)
    assert len(result.hits) == 1


def test_schema_eq():
    schema1 = build_schema()
    schema2 = build_schema()
    schema3 = build_schema_numeric_fields()

    assert schema1 == schema2
    assert schema1 != schema3
    assert schema2 != schema3


def test_facet_eq():
    facet1 = tantivy.Facet.from_string("/europe/france")
    facet2 = tantivy.Facet.from_string("/europe/france")
    facet3 = tantivy.Facet.from_string("/europe/germany")

    assert facet1 == facet2
    assert facet1 != facet3
    assert facet2 != facet3


def test_schema_pickle():
    orig = (
        SchemaBuilder()
        .add_integer_field("id", stored=True, indexed=True)
        .add_unsigned_field("unsigned")
        .add_float_field("rating", stored=True, indexed=True)
        .add_text_field("body", stored=True)
        .add_date_field("date")
        .add_json_field("json")
        .add_bytes_field("bytes")
        .build()
    )

    pickled = pickle.loads(pickle.dumps(orig))

    assert orig == pickled


def test_facet_pickle():
    orig = tantivy.Facet.from_string("/europe/france")
    pickled = pickle.loads(pickle.dumps(orig))

    assert orig == pickled


def test_doc_address_pickle():
    orig = tantivy.DocAddress(42, 123)
    pickled = pickle.loads(pickle.dumps(orig))

    assert orig == pickled


@pytest.fixture(scope="class")
def tie_breaker_index():
    schema = (
        SchemaBuilder()
        .add_text_field("title", stored=True)
        .add_tie_breaker_field("tie")
        .build()
    )
    index = Index(schema)
    with index.writer(15_000_000, 1) as writer:
        for title in ["a", "b", "c"]:
            writer.add_document(Document(title=title))
    index.reload()
    return index


class TestTieBreakerField:
    @staticmethod
    def all_addresses(searcher):
        return [tantivy.DocAddress(0, doc) for doc in range(searcher.num_docs)]

    def test_values_are_consecutive_within_a_segment(self, tie_breaker_index):
        searcher = tie_breaker_index.searcher()
        values = searcher.fast_field_values("tie", self.all_addresses(searcher))
        assert values == list(range(values[0], values[0] + 3))
        assert all(-(2**31) <= value < 2**31 for value in values)

    def test_orders_hits(self, tie_breaker_index):
        searcher = tie_breaker_index.searcher()
        query = tie_breaker_index.parse_query("*")
        hits = searcher.search(
            query, 10, order_by_field="tie", order=tantivy.Order.Desc
        ).hits
        titles = [searcher.doc(address)["title"][0] for _, address in hits]
        assert titles == ["c", "b", "a"]

    def test_is_not_stored(self, tie_breaker_index):
        searcher = tie_breaker_index.searcher()
        doc = searcher.doc(tantivy.DocAddress(0, 0))
        assert doc.to_dict() == {"title": ["a"]}

    def test_ignores_supplied_values(self):
        schema = SchemaBuilder().add_tie_breaker_field("tie").build()
        index = Index(schema)
        with index.writer(15_000_000, 1) as writer:
            for _ in range(3):
                doc = Document()
                doc.add_integer("tie", 7)
                writer.add_document(doc)
        index.reload()
        searcher = index.searcher()
        values = searcher.fast_field_values("tie", self.all_addresses(searcher))
        assert values == list(range(values[0], values[0] + 3))


class TestIndexSorting:
    @staticmethod
    def stored_ranks(index):
        searcher = index.searcher()
        return [
            searcher.doc(tantivy.DocAddress(0, doc))["rank"][0]
            for doc in range(searcher.num_docs)
        ]

    @staticmethod
    def index_ranks(index, ranks):
        writer = index.writer(num_threads=1)
        for rank in ranks:
            doc = Document()
            doc.add_unsigned("rank", rank)
            writer.add_document(doc)
        writer.commit()
        index.reload()

    @staticmethod
    def rank_schema(fast=True):
        return (
            SchemaBuilder()
            .add_unsigned_field("rank", stored=True, fast=fast)
            .build()
        )

    def test_sorts_documents_ascending_by_default(self):
        index = Index(self.rank_schema(), sort_by_field="rank")
        self.index_ranks(index, [3, 1, 2])
        assert self.stored_ranks(index) == [1, 2, 3]

    def test_sorts_documents_descending(self):
        index = Index(
            self.rank_schema(), sort_by_field="rank", sort_order=tantivy.Order.Desc
        )
        self.index_ranks(index, [1, 3, 2])
        assert self.stored_ranks(index) == [3, 2, 1]

    @pytest.mark.parametrize("reuse", [True, False])
    def test_sorts_a_new_index_on_disk(self, tmp_path, reuse):
        index = Index(
            self.rank_schema(), str(tmp_path), reuse=reuse, sort_by_field="rank"
        )
        self.index_ranks(index, [2, 3, 1])
        assert self.stored_ranks(index) == [1, 2, 3]

    def test_without_sort_keeps_insertion_order(self):
        index = Index(self.rank_schema())
        self.index_ranks(index, [3, 1, 2])
        assert self.stored_ranks(index) == [3, 1, 2]

    def test_rejects_a_field_that_is_not_fast(self):
        with pytest.raises(ValueError, match="fast field"):
            Index(self.rank_schema(fast=False), sort_by_field="rank")

    def test_rejects_an_unknown_field(self):
        with pytest.raises(ValueError, match="not found in schema"):
            Index(self.rank_schema(), sort_by_field="missing")


class TestSnippets(object):
    def test_document_snippet(self, dir_index):
        index_dir, _ = dir_index
        doc_schema = build_schema()
        index = Index(doc_schema, str(index_dir))
        query = index.parse_query("sea whale", ["title", "body"])
        searcher = index.searcher()
        result = searcher.search(query)
        assert len(result.hits) == 1

        snippet_generator = SnippetGenerator.create(
            searcher, query, doc_schema, "title"
        )

        for score, doc_address in result.hits:
            doc = searcher.doc(doc_address)
            snippet = snippet_generator.snippet_from_doc(doc)
            highlights = snippet.highlighted()
            assert len(highlights) == 1
            first = highlights[0]
            assert first.start == 20
            assert first.end == 23
            snippet_fragment = snippet.fragment()
            assert snippet_fragment == "The Old Man and the Sea"
            html_snippet = snippet.to_html()
            assert html_snippet == "The Old Man and the <b>Sea</b>"

    def test_snippet_fragment_range(self):
        schema = SchemaBuilder().add_text_field("body", stored=True).build()
        index = Index(schema)
        writer = index.writer()
        body = (
            "He was an old man who fished alone in a skiff in the Gulf Stream "
            "and he had gone eighty-four days now without taking a fish."
        )
        writer.add_document(Document(body=body))
        writer.commit()
        index.reload()

        query = index.parse_query("fish", ["body"])
        searcher = index.searcher()
        _, doc_address = searcher.search(query).hits[0]
        doc = searcher.doc(doc_address)

        snippet_generator = SnippetGenerator.create(
            searcher, query, schema, "body"
        )
        snippet_generator.set_max_num_chars(30)
        snippet = snippet_generator.snippet_from_doc(doc)

        fragment_range = snippet.fragment_range()
        assert len(snippet.fragment()) < len(body)
        assert fragment_range.start > 0
        assert body[fragment_range.start : fragment_range.end] == snippet.fragment()


class TestQuery(object):
    def test_term_query(self, ram_index):
        index = ram_index
        query = Query.term_query(index.schema, "title", "sea")

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]

    def test_term_set_query(self, ram_index):
        index = ram_index

        # Should match 1 document that contains both terms
        terms = ["old", "man"]
        query = Query.term_set_query(index.schema, "title", terms)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]

        # Should not match any document since the term does not exist in the index
        terms = ["a long term that does not exist in the index"]
        query = Query.term_set_query(index.schema, "title", terms)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # Should not match any document when the terms list is empty
        terms = []
        query = Query.term_set_query(index.schema, "title", terms)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # Should fail to create the query due to the invalid object in the terms list
        with pytest.raises(ValueError):
            terms = ["old", object(), "man"]
            query = Query.term_set_query(index.schema, "title", terms)

    def test_all_query(self, ram_index):
        index = ram_index
        query = Query.all_query()

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 3

    def test_empty_query(self, ram_index):
        index = ram_index
        query = Query.empty_query()

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_exists_query(self, index_with_empty_fast_field):
        index = index_with_empty_fast_field
        query = Query.exists_query("body")

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_exists_query_syntax(self, index_with_empty_fast_field):
        index = index_with_empty_fast_field
        searcher = index.searcher()
        parsed = searcher.search(index.parse_query("body:*"), 10).hits
        built = searcher.search(Query.exists_query("body"), 10).hits
        assert [address for _, address in parsed] == [
            address for _, address in built
        ]
        assert len(parsed) == 1

    def test_not_exists_query(self, index_with_empty_fast_field):
        index = index_with_empty_fast_field
        query = Query.boolean_query(
            [
                (Occur.Must, Query.all_query()),
                (Occur.MustNot, Query.exists_query("body")),
            ]
        )

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

    def test_phrase_query(self, ram_index):
        index = ram_index
        searcher = index.searcher()

        query = Query.phrase_query(index.schema, "title", ["old", "man"])
        # should match the title "The Old Man and the Sea"
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        query = Query.phrase_query(index.schema, "title", ["man", "old"])
        # sholdn't match any document
        result = searcher.search(query, 10)
        assert len(result.hits) == 0

        query = Query.phrase_query(index.schema, "title", [(1, "man"), (0, "old")])
        # should match "The Old Man and the Sea" with the given offsets
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        query = Query.phrase_query(index.schema, "title", ["man", "sea"])
        # sholdn't match any document with default slop 0.
        result = searcher.search(query, 10)
        assert len(result.hits) == 0

        query = Query.phrase_query(index.schema, "title", ["man", "sea"], slop=2)
        # should match the title "The Old Man and the Sea" with slop 2.
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        with pytest.raises(ValueError, match="words must not be empty."):
            Query.phrase_query(index.schema, "title", [])

    def test_regex_phrase_query(self, ram_index):
        index = ram_index
        searcher = index.searcher()

        query = Query.regex_phrase_query(index.schema, "title", ["o.d", "ma[nm]"])
        # should match the title "The Old Man and the Sea"
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        query = Query.regex_phrase_query(index.schema, "title", ["man", "old"])
        # sholdn't match any document
        result = searcher.search(query, 10)
        assert len(result.hits) == 0

        query = Query.regex_phrase_query(index.schema, "title", [(1, "[a-m]an"), (0, "old")])
        # should match "The Old Man and the Sea" with the given offsets
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        query = Query.regex_phrase_query(index.schema, "title", ["ma.", "se."])
        # sholdn't match any document with default slop 0.
        result = searcher.search(query, 10)
        assert len(result.hits) == 0

        query = Query.regex_phrase_query(index.schema, "title", ["ma.", "se."], slop=2)
        # should match the title "The Old Man and the Sea" with slop 2.
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        with pytest.raises(ValueError, match="words must not be empty."):
            Query.regex_phrase_query(index.schema, "title", [])

    def test_phrase_prefix_query(self, ram_index):
        index = ram_index
        searcher = index.searcher()

        query = Query.phrase_prefix_query(index.schema, "title", ["old", "man"])
        # should match the title "The Old Man and the Sea"
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        query = Query.phrase_prefix_query(index.schema, "title", ["old", "ma"])
        # should still match the title "The Old Man and the Sea"
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        query = Query.phrase_prefix_query(index.schema, "title", ["man", "old"])
        # sholdn't match any document
        result = searcher.search(query, 10)
        assert len(result.hits) == 0

        query = Query.phrase_prefix_query(index.schema, "title", [(1, "m"), (0, "old")])
        # should match "The Old Man and the Sea" with the given offsets
        result = searcher.search(query, 10)
        assert len(result.hits) == 1

        with pytest.raises(ValueError, match="words must not be empty."):
            Query.phrase_prefix_query(index.schema, "title", [])

    def test_fuzzy_term_query(self, ram_index):
        index = ram_index
        query = Query.fuzzy_term_query(index.schema, "title", "ice")
        # the query "ice" should match "mice"
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["Of Mice and Men"]

        query = Query.fuzzy_term_query(index.schema, "title", "mna")
        # the query "mna" should match "man" since the default transposition cost is 1.
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        titles = set()
        for _, doc_address in result.hits:
            titles.update(index.searcher().doc(doc_address)["title"])
        assert titles == {"The Old Man and the Sea"}

        query = Query.fuzzy_term_query(
            index.schema, "title", "mna", transposition_cost_one=False
        )
        # the query "mna" should not match any doc since the default distance is 1 and transposition cost is set to 2.
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        query = Query.fuzzy_term_query(
            index.schema, "title", "mna", distance=2, transposition_cost_one=False
        )
        # the query "mna" should match both "man" and "men" since distance is set to 2.
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2
        titles = set()
        for _, doc_address in result.hits:
            titles.update(index.searcher().doc(doc_address)["title"])
        assert titles == {"The Old Man and the Sea", "Of Mice and Men"}

        query = Query.fuzzy_term_query(index.schema, "title", "fraken")
        # the query "fraken" should not match any doc.
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        query = Query.fuzzy_term_query(index.schema, "title", "fraken", prefix=True)
        # the query "fraken" should match "franken", the prefix of "frankenstein", with edit distance 1.
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        titles = set()
        for _, doc_address in result.hits:
            titles.update(index.searcher().doc(doc_address)["title"])
        assert titles == {"Frankenstein", "The Modern Prometheus"}

    def test_boolean_query(self, ram_index):
        index = ram_index
        query1 = Query.fuzzy_term_query(index.schema, "title", "ice")
        query2 = Query.fuzzy_term_query(index.schema, "title", "mna")
        query = Query.boolean_query([(Occur.Must, query1), (Occur.Must, query2)])

        # no document should match both queries
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        query = Query.boolean_query([(Occur.Should, query1), (Occur.Should, query2)], minimum_number_should_match=2)

        # it's possible to specify that both queries should match with the minimum_number_should_match argument
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0


        query = Query.boolean_query([(Occur.Should, query1), (Occur.Should, query2)], minimum_number_should_match=1)

        # two documents should match, one for each query
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        titles = set()
        for _, doc_address in result.hits:
            titles.update(index.searcher().doc(doc_address)["title"])
        assert "The Old Man and the Sea" in titles and "Of Mice and Men" in titles

        query = Query.boolean_query([(Occur.MustNot, query1), (Occur.Must, query1)])

        # must not should take precedence over must
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        query = Query.boolean_query(((Occur.Should, query1), (Occur.Should, query2)))

        # the Vec signature should fit the tuple signature
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # test invalid queries
        with pytest.raises(
            ValueError, match="expected tuple of length 2, but got tuple of length 3"
        ):
            Query.boolean_query(
                [
                    (Occur.Must, Occur.Must, query1),
                ]
            )

        # test swapping the order of the tuple
        with pytest.raises(
            TypeError, match=r"'Query' object is not an instance of 'Occur'"
        ):
            Query.boolean_query(
                [
                    (query1, Occur.Must),
                ]
            )

    def test_boolean_query_helpers(self, ram_index: tantivy.Index):
        index = ram_index
        searcher = index.searcher()

        # Queries for testing
        query_sea = Query.term_query(index.schema, "title", "sea")  # Matches "The Old Man and the Sea"
        query_mice = Query.term_query(index.schema, "title", "mice")  # Matches "Of Mice and Men"
        query_old = Query.term_query(index.schema, "title", "old")  # Matches "The Old Man and the Sea"
        query_man = Query.term_query(index.schema, "title", "man")  # Matches "The Old Man and the Sea"

        # Test and_must_match
        # No document contains both "sea" and "mice" in the title
        combined_must = query_sea.and_must_match(query_mice)
        result = searcher.search(combined_must, 10)
        assert len(result.hits) == 0

        # "The Old Man and the Sea" contains both "old" and "man"
        combined_must = query_old.and_must_match(query_man)
        result = searcher.search(combined_must, 10)
        assert len(result.hits) == 1
        searched_doc = searcher.doc(result.hits[0][1])
        assert searched_doc["title"] == ["The Old Man and the Sea"]

        # "The Old Man and the Sea" contains both "old" and "man"
        # (but with many chains)
        combined_must = (
            query_old
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
            .and_must_match(query_man)
        )
        result = searcher.search(combined_must, 10)
        assert len(result.hits) == 1
        searched_doc = searcher.doc(result.hits[0][1])
        assert searched_doc["title"] == ["The Old Man and the Sea"]

        # Test or_should_match
        # Should match documents containing either "sea" or "mice"
        combined_should = query_sea.or_should_match(query_mice)
        result = searcher.search(combined_should, 10)
        assert len(result.hits) == 2
        titles = {searcher.doc(hit[1])["title"][0] for hit in result.hits}
        assert "The Old Man and the Sea" in titles
        assert "Of Mice and Men" in titles

        # Test and_must_not_match
        # All 3 docs contain "and" in the body. We exclude the one with "sea" in the title.
        query_and_body = Query.term_query(index.schema, "body", "and")
        combined_must_not = query_and_body.and_must_not_match(query_sea)
        result = searcher.search(combined_must_not, 10)
        assert len(result.hits) == 2
        titles = {searcher.doc(hit[1])["title"][0] for hit in result.hits}
        assert "The Old Man and the Sea" not in titles

    def test_boolean_query_helpers_multiple_queries(self, ram_index: tantivy.Index):
        index = ram_index
        searcher = index.searcher()

        query_sea = Query.term_query(index.schema, "title", "sea")
        query_mice = Query.term_query(index.schema, "title", "mice")
        query_old = Query.term_query(index.schema, "title", "old")
        query_man = Query.term_query(index.schema, "title", "man")
        query_frankenstein = Query.term_query(index.schema, "title", "frankenstein")
        query_and_body = Query.term_query(index.schema, "body", "and")

        # Multiple queries in a single call
        combined_must = query_old.and_must_match(query_man, query_sea)
        result = searcher.search(combined_must, 10)
        assert len(result.hits) == 1
        assert searcher.doc(result.hits[0][1])["title"] == ["The Old Man and the Sea"]

        combined_should = query_old.or_should_match(query_mice, query_frankenstein)
        result = searcher.search(combined_should, 10)
        assert len(result.hits) == 3

        # A list of queries can be passed with argument unpacking.
        # All 3 docs contain "and" in the body; exclude "sea" and "mice" titles.
        excluded = [query_sea, query_mice]
        combined_must_not = query_and_body.and_must_not_match(*excluded)
        result = searcher.search(combined_must_not, 10)
        assert len(result.hits) == 1
        assert "Frankenstein" in searcher.doc(result.hits[0][1])["title"]

        # Calling with no queries returns an equivalent query
        result = searcher.search(query_old.and_must_match(), 10)
        assert len(result.hits) == 1

    def test_boolean_query_helpers_mixed_chains(self, ram_index: tantivy.Index):
        """Chains mixing AND and OR must group the left-hand side correctly."""
        index = ram_index
        searcher = index.searcher()

        query_mice = Query.term_query(index.schema, "title", "mice")
        query_old = Query.term_query(index.schema, "title", "old")
        query_man = Query.term_query(index.schema, "title", "man")
        query_frankenstein = Query.term_query(index.schema, "title", "frankenstein")

        # (old OR mice) AND frankenstein: no document satisfies both sides,
        # so this must match nothing. The OR group must remain required and
        # not degrade into optional scoring clauses next to the MUST clause.
        combined = query_old.or_should_match(query_mice).and_must_match(
            query_frankenstein
        )
        result = searcher.search(combined, 10)
        assert len(result.hits) == 0

        # (old AND man) OR mice: the AND group must stay grouped, with the
        # OR applying to the whole of it.
        combined = query_old.and_must_match(query_man).or_should_match(query_mice)
        result = searcher.search(combined, 10)
        assert len(result.hits) == 2
        titles = {searcher.doc(hit[1])["title"][0] for hit in result.hits}
        assert titles == {"The Old Man and the Sea", "Of Mice and Men"}

    def test_disjunction_max_query(self, ram_index):
        index = ram_index

        # query1 should match the doc: "The Old Man and the Sea"
        query1 = Query.term_query(index.schema, "title", "sea")
        # query2 should matches the doc: "Of Mice and Men"
        query2 = Query.term_query(index.schema, "title", "mice")
        # the disjunction max query should match both docs.
        query = Query.disjunction_max_query([query1, query2])

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # the disjunction max query should also take a tie_breaker parameter
        query = Query.disjunction_max_query([query1, query2], tie_breaker=0.5)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        with pytest.raises(
            TypeError, match=r"'str' object is not an instance of 'Query'"
        ):
            query = Query.disjunction_max_query(
                [query1, "not a query"], tie_breaker=0.5
            )

    def test_boost_query(self, ram_index):
        index = ram_index
        query1 = Query.term_query(index.schema, "title", "sea")
        boosted_query = Query.boost_query(query1, 2.0)

        # Normal boost query
        assert (
            repr(boosted_query)
            == """Query(Boost(query=TermQuery(Term(field=0, type=Str, "sea")), boost=2))"""
        )

        query2 = Query.fuzzy_term_query(index.schema, "title", "ice")
        combined_query = Query.boolean_query(
            [(Occur.Should, boosted_query), (Occur.Should, query2)]
        )
        boosted_query = Query.boost_query(combined_query, 2.0)

        # Boosted boolean query
        assert (
            repr(boosted_query)
            == """Query(Boost(query=BooleanQuery { subqueries: [(Should, Boost(query=TermQuery(Term(field=0, type=Str, "sea")), boost=2)), (Should, FuzzyTermQuery { term: Term(field=0, type=Str, "ice"), distance: 1, transposition_cost_one: true, prefix: false })], minimum_number_should_match: 1 }, boost=2))"""
        )

        boosted_query = Query.boost_query(query1, 0.1)

        # Check for decimal boost values
        assert (
            repr(boosted_query)
            == """Query(Boost(query=TermQuery(Term(field=0, type=Str, "sea")), boost=0.1))"""
        )

        boosted_query = Query.boost_query(query1, 0.0)

        # Check for zero boost values
        assert (
            repr(boosted_query)
            == """Query(Boost(query=TermQuery(Term(field=0, type=Str, "sea")), boost=0))"""
        )
        result = index.searcher().search(boosted_query, 10)
        for _score, _ in result.hits:
            # the score should be 0.0
            assert _score == pytest.approx(0.0)

        boosted_query = Query.boost_query(Query.boost_query(query1, 0.1), 0.1)

        # Check for nested boost queries
        assert (
            repr(boosted_query)
            == """Query(Boost(query=Boost(query=TermQuery(Term(field=0, type=Str, "sea")), boost=0.1), boost=0.1))"""
        )
        result = index.searcher().search(boosted_query, 10)
        for _score, _ in result.hits:
            # the score should be very small, due to
            # the unknown score of BM25, we can only check for the relative difference
            assert _score == pytest.approx(0.01, rel=1)

        boosted_query = Query.boost_query(query1, -0.1)

        # Check for negative boost values
        assert (
            repr(boosted_query)
            == """Query(Boost(query=TermQuery(Term(field=0, type=Str, "sea")), boost=-0.1))"""
        )

        result = index.searcher().search(boosted_query, 10)
        # Even with a negative boost, the query should still match the document
        assert len(result.hits) == 1
        titles = set()
        for _score, doc_address in result.hits:
            # the score should be negative
            assert _score < 0
            titles.update(index.searcher().doc(doc_address)["title"])
        assert titles == {"The Old Man and the Sea"}

        # wrong query type
        with pytest.raises(
            TypeError, match=r"'int' object is not an instance of 'Query'"
        ):
            Query.boost_query(1, 0.1)

        # wrong boost type
        with pytest.raises(
            TypeError, match=r"must be real number, not str"
        ):
            Query.boost_query(query1, "0.1")

        # no boost type error
        with pytest.raises(
            TypeError,
            match=r"Query.boost_query\(\) missing 1 required positional argument: 'boost'",
        ):
            Query.boost_query(query1)

    def test_regex_query(self, ram_index):
        index = ram_index

        query = Query.regex_query(index.schema, "body", "fish")
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]

        query = Query.regex_query(index.schema, "title", "(?:man|men)")
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]
        _, doc_address = result.hits[1]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["Of Mice and Men"]

        # unknown field in the schema
        with pytest.raises(
            ValueError, match="Field `unknown_field` is not defined in the schema."
        ):
            Query.regex_query(index.schema, "unknown_field", "fish")

        # invalid regex pattern
        with pytest.raises(ValueError, match=r"An invalid argument was passed"):
            Query.regex_query(index.schema, "body", "fish(")

    def test_more_like_this_query(self, ram_index):
        index = ram_index

        # first, search the target doc
        query = Query.term_query(index.schema, "title", "man")
        result = index.searcher().search(query, 1)
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["title"] == ["The Old Man and the Sea"]

        # construct the default MLT Query
        mlt_query = Query.more_like_this_query(doc_address)
        assert (
            repr(mlt_query)
            == "Query(MoreLikeThisQuery { mlt: MoreLikeThis { min_doc_frequency: Some(5), max_doc_frequency: None, min_term_frequency: Some(2), max_query_terms: Some(25), min_word_length: None, max_word_length: None, boost_factor: Some(1.0), stop_words: [] }, target: DocumentAddress(DocAddress { segment_ord: 0, doc_id: 0 }) })"
        )
        result = index.searcher().search(mlt_query, 10)
        assert len(result.hits) == 0

        # construct a fine-tuned MLT Query
        mlt_query = Query.more_like_this_query(
            doc_address,
            min_doc_frequency=2,
            max_doc_frequency=10,
            min_term_frequency=1,
            max_query_terms=10,
            min_word_length=2,
            max_word_length=20,
            boost_factor=2.0,
            stop_words=["fish"],
        )
        assert (
            repr(mlt_query)
            == 'Query(MoreLikeThisQuery { mlt: MoreLikeThis { min_doc_frequency: Some(2), max_doc_frequency: Some(10), min_term_frequency: Some(1), max_query_terms: Some(10), min_word_length: Some(2), max_word_length: Some(20), boost_factor: Some(2.0), stop_words: ["fish"] }, target: DocumentAddress(DocAddress { segment_ord: 0, doc_id: 0 }) })'
        )
        result = index.searcher().search(mlt_query, 10)
        assert len(result.hits) > 0

    def test_more_like_this_document_fields_query(self):
        schema = (
            SchemaBuilder()
            .add_unsigned_field("id", stored=True, indexed=True)
            .add_text_field("title")
            .add_text_field("body")
            .build()
        )
        index = Index(schema)
        writer = index.writer()
        writer.add_document(
            Document.from_dict(
                {
                    "id": 1,
                    "title": "aaa",
                    "body": "the old man and the sea",
                },
                schema,
            )
        )
        writer.add_document(
            Document.from_dict(
                {
                    "id": 2,
                    "title": "bbb",
                    "body": "an old man sailing on the sea",
                },
                schema,
            )
        )
        writer.add_document(
            Document.from_dict(
                {
                    "id": 3,
                    "title": "ccc",
                    "body": "send this message to alice",
                },
                schema,
            )
        )
        writer.commit()
        writer.wait_merging_threads()
        index.reload()

        query_document_fields = {
            "title": "aaa",
            "body": "the old man and the sea",
        }
        mlt_query = Query.more_like_this_document_fields_query(
            schema,
            query_document_fields,
            min_doc_frequency=1,
            min_term_frequency=1,
            max_query_terms=10,
        )
        assert "target: DocumentFields(" in repr(mlt_query)

        result = index.searcher().search(mlt_query, 10)
        hit_ids = {
            index.searcher().doc(doc_address)["id"][0]
            for _, doc_address in result.hits
        }
        assert hit_ids == {1, 2}

    def test_more_like_this_document_fields_query_rejects_unknown_fields(self, ram_index):
        index = ram_index
        query_document_fields = {"unknown_field": "value"}

        with pytest.raises(
            ValueError, match="Field `unknown_field` is not defined in the schema."
        ):
            Query.more_like_this_document_fields_query(index.schema, query_document_fields)

    def test_const_score_query(self, ram_index):
        index = ram_index

        query = Query.regex_query(index.schema, "body", "fish")
        const_score_query = Query.const_score_query(query, score=1.0)
        result = index.searcher().search(const_score_query, 10)
        assert len(result.hits) == 1
        score, _ = result.hits[0]
        # the score should be 1.0
        assert score == pytest.approx(1.0)

        const_score_query = Query.const_score_query(
            Query.const_score_query(query, score=1.0), score=0.5
        )

        result = index.searcher().search(const_score_query, 10)
        assert len(result.hits) == 1
        score, _ = result.hits[0]
        # nested const score queries should retain the
        # score of the outer query
        assert score == pytest.approx(0.5)

        # wrong score type
        with pytest.raises(
            TypeError, match=r"must be real number, not str"
        ):
            Query.const_score_query(query, "0.1")

    def test_range_query_numerics(self, ram_index_numeric_fields):
        index = ram_index_numeric_fields

        # test integer field including both bounds
        query = Query.range_query(index.schema, "id", FieldType.Integer, 1, 2)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # test integer field excluding the lower bound
        query = Query.range_query(
            index.schema, "id", FieldType.Integer, 1, 2, include_lower=False
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["id"][0] == 2

        # test float field including both bounds
        query = Query.range_query(index.schema, "rating", FieldType.Float, 3.5, 4.0)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["id"][0] == 1

        # test float field excluding the lower bound
        query = Query.range_query(
            index.schema, "rating", FieldType.Float, 3.5, 4.0, include_lower=False
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # test float field excluding the upper bound
        query = Query.range_query(
            index.schema, "rating", FieldType.Float, 3.0, 3.5, include_upper=False
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # test if the lower bound is greater than the upper bound
        query = Query.range_query(index.schema, "rating", FieldType.Float, 4.0, 3.5)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # test unbounded upper (>= 4.0)
        query = Query.range_query(
            index.schema, "rating", FieldType.Float, 4.0, None, include_lower=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["id"][0] == 2

        # test unbounded lower (<= 4.0)
        query = Query.range_query(
            index.schema, "rating", FieldType.Float, None, 4.0, include_upper=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        searched_doc = index.searcher().doc(doc_address)
        assert searched_doc["id"][0] == 1

        # both bounds None is an error
        with pytest.raises(ValueError, match="At least one"):
            Query.range_query(index.schema, "rating", FieldType.Float, None, None)

        # test integer field with unbounded upper (id >= 2)
        query = Query.range_query(
            index.schema, "id", FieldType.Integer, 2, None, include_lower=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        assert index.searcher().doc(doc_address)["id"][0] == 2

        # test integer field with unbounded lower (id <= 1)
        query = Query.range_query(
            index.schema, "id", FieldType.Integer, None, 1, include_upper=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        assert index.searcher().doc(doc_address)["id"][0] == 1

    @pytest.mark.parametrize(
        ("lower_bound", "upper_bound", "include_lower", "include_upper", "match"),
        [
            (None, 4.0, False, True, "include_lower"),
            (3.0, None, True, False, "include_upper"),
        ],
    )
    def test_range_query_contradictory_include_and_none_bound(
        self,
        ram_index_numeric_fields,
        lower_bound: float | None,
        upper_bound: float | None,
        include_lower: bool,
        include_upper: bool,
        match: str,
    ):
        index = ram_index_numeric_fields
        with pytest.raises(ValueError, match=match):
            Query.range_query(
                index.schema,
                "rating",
                FieldType.Float,
                lower_bound,
                upper_bound,
                include_lower=include_lower,
                include_upper=include_upper,
            )

    def test_range_query_numerics_with_inverted_index(self, ram_index_numeric_fields):
        index = ram_index_numeric_fields

        # test integer field including both bounds
        query = Query.range_query(index.schema, "id", FieldType.Integer, 1, 2, use_inverted_index=True)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # test integer field excluding the lower bound
        query = Query.range_query(index.schema, "id", FieldType.Integer, 1, 2, use_inverted_index=True, include_lower=False)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # test unbounded upper with inverted index (id >= 2)
        query = Query.range_query(
            index.schema, "id", FieldType.Integer, 2, None, include_lower=True, use_inverted_index=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_range_query_dates(self, ram_index_with_date_field):
        index = ram_index_with_date_field

        # test date field including both bounds
        query = Query.range_query(
            index.schema,
            "date",
            FieldType.Date,
            datetime.datetime(2020, 1, 1),
            datetime.datetime(2022, 1, 1),
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # test date field excluding the lower bound
        query = Query.range_query(
            index.schema,
            "date",
            FieldType.Date,
            datetime.datetime(2020, 1, 1),
            datetime.datetime(2021, 1, 1),
            include_lower=False,
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # test date field excluding the upper bound
        query = Query.range_query(
            index.schema,
            "date",
            FieldType.Date,
            datetime.datetime(2020, 1, 1),
            datetime.datetime(2021, 1, 1),
            include_upper=False,
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # test date field with unbounded upper (date >= 2021-01-02)
        query = Query.range_query(
            index.schema,
            "date",
            FieldType.Date,
            datetime.datetime(2021, 1, 2),
            None,
            include_lower=True,
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # test date field with unbounded lower (date <= 2021-01-01)
        query = Query.range_query(
            index.schema,
            "date",
            FieldType.Date,
            None,
            datetime.datetime(2021, 1, 1),
            include_upper=True,
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

    def test_term_query_dates(self, ram_index_with_date_field):
        index = ram_index_with_date_field

        # A naive datetime is interpreted as UTC and matches the doc indexed
        # with the same wall-clock value.
        query = Query.term_query(
            index.schema,
            "date",
            datetime.datetime(2021, 1, 1),
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, addr = result.hits[0]
        assert index.searcher().doc(addr)["id"] == [1]

        # A tz-aware datetime pointing at the same instant matches the same
        # doc, exercising the datetime -> tantivy DateTime conversion in the
        # query path.
        aware = datetime.datetime(
            2021, 1, 1, tzinfo=datetime.timezone.utc
        )
        query = Query.term_query(index.schema, "date", aware)
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1
        _, addr = result.hits[0]
        assert index.searcher().doc(addr)["id"] == [1]

        # A datetime that no document was indexed with matches nothing.
        query = Query.term_query(
            index.schema,
            "date",
            datetime.datetime(2021, 1, 3),
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

    def test_term_set_query_dates(self, ram_index_with_date_field):
        index = ram_index_with_date_field

        # A set of datetimes matches every document indexed with one of them.
        # The first is tz-aware and the second naive, so both the aware and
        # naive conversion paths are covered.
        query = Query.term_set_query(
            index.schema,
            "date",
            [
                datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc),
                datetime.datetime(2021, 1, 2),
            ],
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2
        ids = sorted(
            index.searcher().doc(addr)["id"][0] for _, addr in result.hits
        )
        assert ids == [1, 2]

    def test_range_query_ip_addrs(self, ram_index_with_ip_addr_field):
        index = ram_index_with_ip_addr_field

        # test ip address field including both bounds
        query = Query.range_query(
            index.schema, "ip_addr", FieldType.IpAddr, "10.0.0.0", "10.0.255.255"
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

        query = Query.range_query(
            index.schema, "ip_addr", FieldType.IpAddr, "0.0.0.0", "255.255.255.255"
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # test ip address field excluding the lower bound
        query = Query.range_query(
            index.schema,
            "ip_addr",
            FieldType.IpAddr,
            "10.0.0.1",
            "10.0.0.255",
            include_lower=False,
        )

        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # test ip address field excluding the upper bound
        query = Query.range_query(
            index.schema,
            "ip_addr",
            FieldType.IpAddr,
            "127.0.0.0",
            "127.0.0.1",
            include_upper=False,
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 0

        # test loopback address
        query = Query.range_query(
            index.schema, "ip_addr", FieldType.IpAddr, "::1", "::1"
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 1

        # test unbounded upper (ip >= 10.0.0.1): matches 10.0.0.1 and 127.0.0.1
        query = Query.range_query(
            index.schema, "ip_addr", FieldType.IpAddr, "10.0.0.1", None, include_lower=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

        # test unbounded lower (ip <= 10.0.0.1): matches ::1 and 10.0.0.1
        query = Query.range_query(
            index.schema, "ip_addr", FieldType.IpAddr, None, "10.0.0.1", include_upper=True
        )
        result = index.searcher().search(query, 10)
        assert len(result.hits) == 2

    def test_range_query_invalid_types(
        self,
        ram_index,
        ram_index_numeric_fields,
        ram_index_with_date_field,
        ram_index_with_ip_addr_field,
    ):
        index = ram_index
        with pytest.raises(
            ValueError,
            match="Field type mismatch: field 'title' is type Str, but got I64",
        ):
            _ = Query.range_query(index.schema, "title", FieldType.Integer, 1, 2)

        index = ram_index_numeric_fields
        with pytest.raises(
            ValueError,
            match="Field type mismatch: field 'id' is type I64, but got F64",
        ):
            _ = Query.range_query(index.schema, "id", FieldType.Float, 1.0, 2.0)

        index = ram_index_with_date_field
        with pytest.raises(
            ValueError,
            match="Field type mismatch: field 'date' is type Date, but got I64",
        ):
            _ = Query.range_query(index.schema, "date", FieldType.Integer, 1, 2)

        index = ram_index_with_ip_addr_field
        with pytest.raises(
            ValueError,
            match="Field type mismatch: field 'ip_addr' is type IpAddr, but got I64",
        ):
            _ = Query.range_query(index.schema, "ip_addr", FieldType.Integer, 1, 2)

    def test_range_query_unsupported_types(self, ram_index):
        index = ram_index
        with pytest.raises(
            ValueError, match="Text fields are not supported for range queries."
        ):
            Query.range_query(index.schema, "title", FieldType.Text, 1, 2)

        with pytest.raises(
            ValueError, match="Json fields are not supported for range queries."
        ):
            Query.range_query(index.schema, "title", FieldType.Json, 1, 2)

        with pytest.raises(
            ValueError, match="Bytes fields are not supported for range queries."
        ):
            Query.range_query(index.schema, "title", FieldType.Bytes, 1, 2)

        with pytest.raises(
            ValueError, match="Facet fields are not supported for range queries."
        ):
            Query.range_query(index.schema, "title", FieldType.Facet, 1, 2)

    def test_term_query_unsigned_field(self):
        """term_query must correctly match documents on unsigned (u64) fields.

        Previously, make_term() used extract_value() which always inferred
        Python integers as i64.  For a u64 schema field this produced a
        mistyped Term that never matched any document, silently returning 0
        hits regardless of the value passed.
        """
        schema = (
            SchemaBuilder()
            .add_unsigned_field("uid", stored=True, indexed=True)
            .add_text_field("body", stored=True)
            .build()
        )
        index = Index(schema, None)
        with index.writer(15_000_000, 1) as writer:
            doc = Document()
            doc.add_unsigned("uid", 1)
            doc.add_text("body", "hello world")
            writer.add_document(doc)

            doc = Document()
            doc.add_unsigned("uid", 2)
            doc.add_text("body", "goodbye world")
            writer.add_document(doc)

        index.reload()
        searcher = index.searcher()

        # Exact match on a u64 field - previously always returned 0 hits.
        query = Query.term_query(index.schema, "uid", 1)
        result = searcher.search(query, 10)
        assert len(result.hits) == 1, (
            "term_query on a u64 field returned no hits; "
            "integer was likely extracted as i64"
        )
        _, doc_address = result.hits[0]
        assert searcher.doc(doc_address)["uid"][0] == 1

        # Second value also resolves correctly.
        query = Query.term_query(index.schema, "uid", 2)
        result = searcher.search(query, 10)
        assert len(result.hits) == 1
        _, doc_address = result.hits[0]
        assert searcher.doc(doc_address)["uid"][0] == 2

        # Non-existent value returns no hits.
        query = Query.term_query(index.schema, "uid", 999)
        result = searcher.search(query, 10)
        assert len(result.hits) == 0


class TestTokenizers:
    def test_build_and_register_simple_tokenizer(self):
        custom_analyzer = (
            tantivy.TextAnalyzerBuilder(tokenizer=tantivy.Tokenizer.whitespace())
            .filter(tantivy.Filter.lowercase())
            .build()
        )

        doc_text = "#03 8903 HELLO"
        # Check that string is split on whitespace and lowercased.
        assert ["#03", "8903", "hello"] == custom_analyzer.analyze(doc_text)

        schema = (
            tantivy.SchemaBuilder()
            .add_text_field("content", fast=True, tokenizer_name="custom_analyzer")
            .build()
        )

        index = tantivy.Index(schema)
        index.register_tokenizer("custom_analyzer", custom_analyzer)
        index.register_fast_field_tokenizer("custom_analyzer", custom_analyzer)


        writer = index.writer()
        doc = Document(content=doc_text)
        writer.add_document(doc)
        writer.commit()
        index.reload()  # Index must be reloaded for search to work.

        query = Query.term_query(schema, field_name="content", field_value="#03")
        result = index.searcher().search(query, 1)
        assert len(result.hits) == 1

        with pytest.raises(AssertionError):
            # Uppercase term 'HELLO' should not be matchable,
            # as 'HELLO' was lowercased to 'hello' by the analyzer.
            query = Query.term_query(schema, field_name="content", field_value="HELLO")
            result = index.searcher().search(query, 1)
            assert len(result.hits) == 1

    def test_build_regex_tokenizer_with_simple_pattern(self):
        token_pattern = r"(?i)[a-z]+"
        analyzer = tantivy.TextAnalyzerBuilder(
            tokenizer=tantivy.Tokenizer.regex(token_pattern)
        ).build()
        doc_text = "all00of00these00words"
        assert ["all", "of", "these", "words"] == analyzer.analyze(doc_text)

    def test_build_regex_tokenizer_with_bad_pattern(self):
        token_pattern = r"(?i)[a-z+"
        with pytest.raises(ValueError, match="Invalid regex pattern"):
            # Implementation detail: The invalid regex error arises
            # within the Builder, not the wrapped Tokenizer.
            tantivy.TextAnalyzerBuilder(
                tokenizer=tantivy.Tokenizer.regex(token_pattern)
            )

    def test_build_ngram_tokenizer(self):
        analyzer = tantivy.TextAnalyzerBuilder(
            tokenizer=tantivy.Tokenizer.ngram(min_gram=2, max_gram=3)
        ).build()
        doc_text = "ferrous"
        assert [
            "fe",
            "fer",
            "er",
            "err",
            "rr",
            "rro",
            "ro",
            "rou",
            "ou",
            "ous",
            "us",
        ] == analyzer.analyze(doc_text)

    def test_build_tokenizer_w_stopword_filter(self):
        analyzer = (
            tantivy.TextAnalyzerBuilder(tokenizer=tantivy.Tokenizer.simple())
            .filter(tantivy.Filter.stopword("english"))
            .build()
        )
        doc_text = "the bad wolf buys an axe"
        assert ["bad", "wolf", "buys", "axe"] == analyzer.analyze(doc_text)

    @pytest.mark.parametrize(
        "language", ["arabic", "greek", "romanian", "tamil", "turkish"]
    )
    def test_build_tokenizer_w_stopword_filter_no_builtin_list(self, language):
        # These languages have a stemmer, but tantivy has no builtin stop word list
        builder = tantivy.TextAnalyzerBuilder(tokenizer=tantivy.Tokenizer.simple())
        with pytest.raises(ValueError, match="stop word list"):
            builder.filter(tantivy.Filter.stopword(language))

    def test_build_tokenizer_w_custom_stopwords_filter(self):
        analyzer = (
            tantivy.TextAnalyzerBuilder(tokenizer=tantivy.Tokenizer.simple())
            .filter(tantivy.Filter.stopword("english"))
            .filter(tantivy.Filter.custom_stopword(["like"]))
            .build()
        )
        doc_text = "that is, like, such a weird way to, like, test"
        assert ["weird", "way", "test"] == analyzer.analyze(doc_text)

    def test_delete_documents_by_query(self):
        schema_builder = SchemaBuilder()
        schema_builder.add_text_field("id", fast=True)
        schema = schema_builder.build()
        index = Index(schema)
        writer = index.writer()
        id_str = "test-1"
        source_doc = {
            "id": id_str,
        }
        writer.add_json(json.dumps(source_doc))
        writer.commit()
        writer.wait_merging_threads()
        index.reload()

        query = index.parse_query(f"id:{id_str}")
        result = index.searcher().search(query)
        assert result.count == 1

        writer = index.writer()
        writer.delete_documents_by_query(query)
        writer.commit()
        writer.wait_merging_threads()

        index.reload()
        result = index.searcher().search(query)
        index.reload()
        assert result.count == 0

    @pytest.mark.parametrize(
        "query_string",
        [
            "hello world",
            "title:hello",
            "title:hello AND body:world",
            "title:hello OR title:world",
            "title:hello NOT body:spam",
            '"hello world"',
            "year:[2000 TO 2020]",
            "title:hello^2.0",
            "title:hel*",
            "title:hello~2",
            "",
        ],
    )
    def test_parse_query_valid(self, query_string):
        """Test parsing valid queries returns a dict AST"""
        ast = tantivy.parse_query(query_string)
        assert ast is not None
        assert isinstance(ast, dict)

    def test_parse_query_invalid(self):
        """Test that invalid query raises ValueError"""
        with pytest.raises(ValueError):
            tantivy.parse_query("title:")

    @pytest.mark.parametrize(
        "query_string",
        [
            "hello world",
            "title: AND body:world",
            "title:hello AND body:world OR author:john",
            "",
        ],
    )
    def test_parse_query_lenient(self, query_string):
        """Test lenient parsing returns AST and errors list"""
        ast, errors = tantivy.parse_query_lenient(query_string)
        assert ast is not None
        assert isinstance(ast, dict)
        assert isinstance(errors, list)

    def test_parse_query_lenient_valid_no_errors(self):
        """Test lenient parsing with valid query returns no errors"""
        ast, errors = tantivy.parse_query_lenient("hello world")
        assert ast is not None
        assert isinstance(ast, dict)
        assert isinstance(errors, list)
        assert len(errors) == 0


class TestFastFieldValues:
    """Tests for Searcher.fast_field_values()."""

    @pytest.fixture(scope="class")
    def fast_index(self):
        schema = (
            SchemaBuilder()
            .add_unsigned_field("doc_id", stored=True, indexed=True, fast=True)
            .add_integer_field("rank", stored=True, indexed=True, fast=True)
            .add_float_field("score", stored=True, indexed=True, fast=True)
            .add_boolean_field("active", stored=True, indexed=True)
            .add_boolean_field("flag", stored=True, indexed=True, fast=True)
            .add_text_field("body", stored=True)
            .add_text_field("tag", stored=True, fast=True)
            .build()
        )
        index = Index(schema, None)
        with index.writer(15_000_000, 1) as writer:
            doc = Document()
            doc.add_unsigned("doc_id", 101)
            doc.add_integer("rank", -10)
            doc.add_float("score", 1.5)
            doc.add_boolean("active", True)
            doc.add_boolean("flag", True)
            doc.add_text("body", "alpha beta gamma")
            doc.add_text("tag", "news")
            writer.add_document(doc)

            doc = Document()
            doc.add_unsigned("doc_id", 202)
            doc.add_integer("rank", 0)
            doc.add_float("score", 2.5)
            doc.add_boolean("active", False)
            doc.add_boolean("flag", False)
            doc.add_text("body", "beta gamma delta")
            doc.add_text("tag", "sports")
            writer.add_document(doc)

            doc = Document()
            doc.add_unsigned("doc_id", 303)
            doc.add_integer("rank", 10)
            doc.add_float("score", 0.5)
            doc.add_boolean("active", True)
            doc.add_boolean("flag", True)
            doc.add_text("body", "gamma delta epsilon")
            doc.add_text("tag", "news")
            writer.add_document(doc)
        index.reload()
        return index

    def test_returns_values_in_hit_order(self, fast_index):
        searcher = fast_index.searcher()
        query = fast_index.parse_query("beta", ["body"])
        result = searcher.search(query, 10)
        addrs = [addr for _, addr in result.hits]
        ids = searcher.fast_field_values("doc_id", addrs)
        assert len(ids) == len(addrs)
        # Cross-check: each value matches what stored doc reports
        for addr, fast_id in zip(addrs, ids):
            stored_id = searcher.doc(addr).to_dict()["doc_id"][0]
            assert fast_id == stored_id

    def test_all_docs_covered(self, fast_index):
        searcher = fast_index.searcher()
        query = fast_index.parse_query("gamma", ["body"])
        result = searcher.search(query, 10)
        addrs = [addr for _, addr in result.hits]
        ids = searcher.fast_field_values("doc_id", addrs)
        assert set(ids) == {101, 202, 303}

    def test_empty_input_returns_empty(self, fast_index):
        searcher = fast_index.searcher()
        assert searcher.fast_field_values("doc_id", []) == []

    def test_single_match(self, fast_index):
        searcher = fast_index.searcher()
        query = fast_index.parse_query("alpha", ["body"])
        result = searcher.search(query, 10)
        addrs = [addr for _, addr in result.hits]
        ids = searcher.fast_field_values("doc_id", addrs)
        assert ids == [101]

    @pytest.mark.parametrize(("field_name", "expected"), [
        pytest.param("rank", {-10, 0, 10}, id="i64"),
        pytest.param("score", {0.5, 1.5, 2.5}, id="f64"),
        pytest.param("flag", {True, False}, id="bool"),
    ])
    def test_typed_fields(self, fast_index, field_name, expected):
        searcher = fast_index.searcher()
        query = fast_index.parse_query("gamma", ["body"])
        result = searcher.search(query, 10)
        addrs = [addr for _, addr in result.hits]
        assert set(searcher.fast_field_values(field_name, addrs)) == expected

    def test_unknown_field_raises(self, fast_index):
        """ValueError for a field name that does not exist in the schema."""
        searcher = fast_index.searcher()
        query = fast_index.parse_query("gamma", ["body"])
        result = searcher.search(query, 1)
        addrs = [addr for _, addr in result.hits]
        with pytest.raises(ValueError, match="Unknown field"):
            searcher.fast_field_values("nonexistent", addrs)

    def test_non_fast_field_raises(self, fast_index):
        """ValueError when the field exists but is not declared fast."""
        searcher = fast_index.searcher()
        query = fast_index.parse_query("gamma", ["body"])
        result = searcher.search(query, 1)
        addrs = [addr for _, addr in result.hits]
        with pytest.raises(ValueError, match="not a fast field"):
            searcher.fast_field_values("active", addrs)

    def test_unsupported_type_raises(self, fast_index):
        """ValueError when the field is fast but has an unsupported type (text)."""
        searcher = fast_index.searcher()
        query = fast_index.parse_query("gamma", ["body"])
        result = searcher.search(query, 1)
        addrs = [addr for _, addr in result.hits]
        # Text fast fields store term ids, not scalar values — unsupported.
        with pytest.raises(ValueError, match="unsupported type"):
            searcher.fast_field_values("tag", addrs)


class TestTermsWithPrefix:
    """Tests for Searcher.terms_with_prefix()."""

    @pytest.fixture(scope="class")
    def prefix_index(self):
        """Single-segment index with predictable term frequencies."""
        schema = (
            SchemaBuilder()
            .add_text_field("body", stored=False)
            .add_unsigned_field("owner_id", stored=True, indexed=True, fast=True)
            .build()
        )
        index = Index(schema, None)
        with index.writer(15_000_000, 1) as writer:
            # apple: 2 docs, apricot: 1 doc, banana: 1 doc, cherry: 1 doc, date: 1 doc
            doc = Document()
            doc.add_text("body", "apple banana")
            doc.add_unsigned("owner_id", 1)
            writer.add_document(doc)
            doc = Document()
            doc.add_text("body", "apple apricot")
            doc.add_unsigned("owner_id", 2)
            writer.add_document(doc)
            doc = Document()
            doc.add_text("body", "cherry date")
            doc.add_unsigned("owner_id", 1)
            writer.add_document(doc)
        index.reload()
        return index

    @pytest.fixture(scope="class")
    def multi_seg_index(self):
        """Two-segment index — same 3 docs as prefix_index split across commits.

        wait_merging_threads() is intentionally omitted: calling it lets the
        default merge policy collapse the two small segments into one, which
        would defeat the purpose of this fixture.
        """
        schema = (
            SchemaBuilder()
            .add_text_field("body", stored=False)
            .build()
        )
        index = Index(schema, None)
        # Two separate commits → two segments (no merge policy invoked yet)
        with index.writer(15_000_000, 1) as writer:
            doc = Document()
            doc.add_text("body", "apple banana")
            writer.add_document(doc)
        # Reload between commits forces a new segment on the next write
        index.reload()
        with index.writer(15_000_000, 1) as writer:
            doc = Document()
            doc.add_text("body", "apple apricot")
            writer.add_document(doc)
        index.reload()
        return index

    @pytest.fixture(scope="class")
    def filtered_index(self):
        """4-doc index: 2 owned by user 1, 2 owned by user 2.
        All docs contain 'apple'; 'exclusive' only in user-2 docs."""
        schema = (
            SchemaBuilder()
            .add_text_field("body", stored=False)
            .add_unsigned_field("owner_id", stored=True, indexed=True, fast=True)
            .build()
        )
        index = Index(schema, None)
        with index.writer(15_000_000, 1) as writer:
            for _ in range(2):
                doc = Document()
                doc.add_text("body", "apple common")
                doc.add_unsigned("owner_id", 1)
                writer.add_document(doc)
            for _ in range(2):
                doc = Document()
                doc.add_text("body", "apple exclusive")
                doc.add_unsigned("owner_id", 2)
                writer.add_document(doc)
        index.reload()
        return index

    # ------------------------------------------------------------------ tests

    def test_basic_prefix_match(self, prefix_index):
        """Returns correct terms and counts for a simple prefix."""
        searcher = prefix_index.searcher()
        results = searcher.terms_with_prefix("body", "ap")
        terms = [t for t, _ in results]
        counts = {t: c for t, c in results}
        assert "apple" in terms
        assert "apricot" in terms
        assert "banana" not in terms
        assert counts["apple"] == 2
        assert counts["apricot"] == 1

    def test_sorted_by_count_descending_then_alpha(self, prefix_index):
        """Higher-count terms come first; ties broken alphabetically."""
        searcher = prefix_index.searcher()
        results = searcher.terms_with_prefix("body", "")  # all terms
        counts = [c for _, c in results]
        assert counts == sorted(counts, reverse=True)
        # Find all terms with the same count and check alphabetical order within
        for _, group in groupby(results, key=lambda x: x[1]):
            group_terms = [t for t, _ in group]
            assert group_terms == sorted(group_terms)

    def test_multi_segment_counts_summed(self, multi_seg_index):
        """Counts are summed correctly across segments."""
        assert multi_seg_index.searcher().num_segments >= 2
        results = multi_seg_index.searcher().terms_with_prefix("body", "ap")
        counts = {t: c for t, c in results}
        assert counts["apple"] == 2
        assert counts["apricot"] == 1

    def test_filter_query_path(self, filtered_index):
        """filter_query restricts counts to matching docs only."""
        searcher = filtered_index.searcher()
        schema = filtered_index.schema
        filter_q = Query.term_query(schema, "owner_id", 2)
        # Use empty prefix so all terms are reachable
        results = searcher.terms_with_prefix("body", "", filter_query=filter_q)
        counts = {t: c for t, c in results}
        # user 2 has 2 docs each containing 'apple' and 'exclusive'
        assert counts.get("apple") == 2
        assert "common" not in counts
        assert "exclusive" in counts

    def test_filter_matches_nothing(self, filtered_index):
        """Returns [] when the filter matches no documents."""
        searcher = filtered_index.searcher()
        schema = filtered_index.schema
        # owner_id 99 does not exist
        filter_q = Query.term_query(schema, "owner_id", 99)
        assert searcher.terms_with_prefix("body", "ap", filter_query=filter_q) == []

    def test_limit_truncation(self, prefix_index):
        """Exactly `limit` results returned, and they are the correct top-N."""
        searcher = prefix_index.searcher()
        all_results = searcher.terms_with_prefix("body", "")
        limited = searcher.terms_with_prefix("body", "", limit=2)
        assert len(limited) == 2
        # The top-2 from the full list must equal the limited result
        assert limited == all_results[:2]

    def test_empty_prefix_returns_all_terms(self, prefix_index):
        """Empty prefix returns every term in the field."""
        searcher = prefix_index.searcher()
        results = searcher.terms_with_prefix("body", "")
        terms = {t for t, _ in results}
        assert {"apple", "apricot", "banana", "cherry", "date"} == terms

    def test_unknown_field_raises(self, prefix_index):
        """ValueError when field_name is not in the schema."""
        with pytest.raises(ValueError, match="is not defined in the schema"):
            prefix_index.searcher().terms_with_prefix("nonexistent", "ap")

    def test_non_text_field_raises(self, prefix_index):
        """ValueError when the field exists but is not a text field."""
        with pytest.raises(ValueError, match="not an indexed text field"):
            prefix_index.searcher().terms_with_prefix("owner_id", "ap")

    def test_no_filter_equals_all_docs_filter(self, filtered_index):
        """filter_query=None and a query matching all docs give identical results
        including the same ordering."""
        searcher = filtered_index.searcher()
        no_filter = searcher.terms_with_prefix("body", "")
        all_docs_q = filtered_index.parse_query("apple OR common OR exclusive", ["body"])
        with_filter = searcher.terms_with_prefix("body", "", filter_query=all_docs_q)
        assert no_filter == with_filter
