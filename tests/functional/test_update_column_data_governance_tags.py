import pytest
from dbt.tests.util import run_dbt, get_connection, relation_from_name, write_config_file
from dbt.adapters.bigquery import BigQueryRelation

_DATA_GOV_TAG_MODEL = """{{
  config(
    materialized='table',
    persist_docs={ 'columns': true }
  )
}}

select
  struct(
    1 as field
  ) as first_struct,
  2 as direct_col
"""

_DATA_GOV_TAG_YML = """version: 2

models:
- name: data_gov_tag_table
  columns:
  - name: first_struct
  - name: first_struct.field
    data_governance_tags:
      - '{{ var("data_gov_tag_key") }}:{{ var("data_gov_tag_val") }}'
  - name: direct_col
    data_governance_tags:
      '{{ var("data_gov_tag_key") }}': '{{ var("data_gov_tag_val") }}'
"""

_DATA_GOV_TAG_YML_CLEARED = """version: 2

models:
- name: data_gov_tag_table
  columns:
  - name: first_struct
  - name: first_struct.field
  - name: direct_col
"""

_TAG_KEY = "projects/dbt-test-env/tagKeys/123456789"
_TAG_VAL = "confidential"
_MODEL_NAME = "data_gov_tag_table"


class TestBigqueryUpdateColumnDataGovernanceTags:
    """See BQ docs for more info on data governance tags:
    https://cloud.google.com/bigquery/docs/column-level-security-data-governance-tags"""

    @pytest.fixture(scope="class")
    def project_config_update(self):
        return {
            "config-version": 2,
            "vars": {
                "data_gov_tag_key": _TAG_KEY,
                "data_gov_tag_val": _TAG_VAL,
            },
        }

    @pytest.fixture(scope="class")
    def models(self):
        return {f"{_MODEL_NAME}.sql": _DATA_GOV_TAG_MODEL, "schema.yml": _DATA_GOV_TAG_YML}

    def test_bigquery_update_and_delete_column_data_governance_tags(self, project):
        results = run_dbt(["run", "-f", "--models", _MODEL_NAME])
        assert len(results) == 1

        relation: BigQueryRelation = relation_from_name(project.adapter, _MODEL_NAME)
        adapter = project.adapter
        with get_connection(project.adapter) as conn:
            table = conn.handle.get_table(
                adapter.connections.get_bq_table(
                    relation.database, relation.schema, relation.table
                )
            )
            for schema_field in table.schema:
                if schema_field.name == "first_struct":
                    for subfield in schema_field.fields:
                        assert subfield._properties.get("dataGovernanceTagsInfo") == {
                            "dataGovernanceTags": {_TAG_KEY: _TAG_VAL}
                        }
                elif schema_field.name == "direct_col":
                    assert schema_field._properties.get("dataGovernanceTagsInfo") == {
                        "dataGovernanceTags": {_TAG_KEY: _TAG_VAL}
                    }

        # Verify deletion / clearing
        write_config_file(
            _DATA_GOV_TAG_YML_CLEARED, project.project_root + "/models", "schema.yml"
        )
        new_results = run_dbt(["run", "-f", "--models", _MODEL_NAME])
        assert len(new_results) == 1

        with get_connection(project.adapter) as conn:
            table = conn.handle.get_table(
                adapter.connections.get_bq_table(
                    relation.database, relation.schema, relation.table
                )
            )
            for schema_field in table.schema:
                if schema_field.name == "first_struct":
                    for subfield in schema_field.fields:
                        gov_info = subfield._properties.get("dataGovernanceTagsInfo", {})
                        assert gov_info.get("dataGovernanceTags") in (None, {})
                elif schema_field.name == "direct_col":
                    gov_info = schema_field._properties.get("dataGovernanceTagsInfo", {})
                    assert gov_info.get("dataGovernanceTags") in (None, {})
