import unittest
from unittest.mock import MagicMock, patch

from google.cloud.bigquery import SchemaField, Table as BigQueryTable, TableReference, DatasetReference
from dbt.adapters.bigquery.impl import BigQueryAdapter
from dbt.adapters.bigquery.relation import BigQueryRelation


class TestBigQueryDataGovernanceTags(unittest.TestCase):
    def test_parse_data_governance_tags_dict(self):
        # Direct dict
        raw = {"my-project/pii": "restricted", "123456789012/tag_key": "val"}
        parsed = BigQueryAdapter._parse_data_governance_tags(raw)
        self.assertEqual(parsed, {"my-project/pii": "restricted", "123456789012/tag_key": "val"})

    def test_parse_data_governance_tags_list_of_dicts(self):
        # snake_case tag_key / tag_value
        raw = [{"tag_key": "my-project/pii", "tag_value": "restricted"}]
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw),
            {"my-project/pii": "restricted"},
        )

        # camelCase tagKey / tagValue
        raw = [{"tagKey": "my-project/pii", "tagValue": "restricted"}]
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw),
            {"my-project/pii": "restricted"},
        )

        # key / value
        raw = [{"key": "my-project/pii", "value": "restricted"}]
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw),
            {"my-project/pii": "restricted"},
        )

        # namespacedTagKey / namespacedTagValue
        raw = [{"namespacedTagKey": "123456/pii", "namespacedTagValue": "123456/pii/restricted"}]
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw),
            {"123456/pii": "restricted"},
        )

    def test_parse_data_governance_tags_list_of_pairs(self):
        raw = [["my-project/pii", "restricted"], ["my-project/dept", "finance"]]
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw),
            {"my-project/pii": "restricted", "my-project/dept": "finance"},
        )

    def test_parse_data_governance_tags_strings(self):
        # colon separated
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(["my-project/pii:restricted"]),
            {"my-project/pii": "restricted"},
        )
        # equals separated
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(["my-project/pii=restricted"]),
            {"my-project/pii": "restricted"},
        )
        # namespaced path with 3 parts (parent/key/val)
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(["123456789012/pii_key/restricted_val"]),
            {"123456789012/pii_key": "restricted_val"},
        )
        # single string
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags("my-project/pii:restricted"),
            {"my-project/pii": "restricted"},
        )

    def test_parse_data_governance_tags_api_structures(self):
        raw_api = {"dataGovernanceTags": {"my-project/pii": "restricted"}}
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw_api),
            {"my-project/pii": "restricted"},
        )

        raw_bindings = {
            "tagBindings": [
                {"tagKey": "my-project/pii", "tagValue": "restricted"}
            ]
        }
        self.assertEqual(
            BigQueryAdapter._parse_data_governance_tags(raw_bindings),
            {"my-project/pii": "restricted"},
        )

    def test_parse_data_governance_tags_empty_or_none(self):
        self.assertEqual(BigQueryAdapter._parse_data_governance_tags(None), {})
        self.assertEqual(BigQueryAdapter._parse_data_governance_tags([]), {})
        self.assertEqual(BigQueryAdapter._parse_data_governance_tags({}), {})
        self.assertEqual(BigQueryAdapter._parse_data_governance_tags(""), {})

    def test_update_column_dict_flat_columns(self):
        adapter = object.__new__(BigQueryAdapter)

        bq_column = SchemaField("email", "STRING", description="old description").to_api_repr()
        dbt_columns = {
            "email": {
                "name": "email",
                "description": "User email address",
                "data_governance_tags": {"my-project/pii": "restricted"},
                "policy_tags": ["projects/p/locations/l/taxonomies/t/policyTags/pt1"],
            }
        }

        updated = adapter._update_column_dict(bq_column, dbt_columns)

        self.assertEqual(updated["description"], "User email address")
        self.assertEqual(
            updated["policyTags"],
            {"names": ["projects/p/locations/l/taxonomies/t/policyTags/pt1"]},
        )
        self.assertEqual(
            updated["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/pii": "restricted"}},
        )

        # Roundtrip to SchemaField
        sf = SchemaField.from_api_repr(updated)
        self.assertEqual(sf.name, "email")
        self.assertEqual(sf.description, "User email address")
        self.assertEqual(
            sf.to_api_repr()["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/pii": "restricted"}},
        )

    def test_update_column_dict_aliases(self):
        adapter = object.__new__(BigQueryAdapter)

        # Test governance_tags alias
        bq_col1 = SchemaField("ssn", "STRING").to_api_repr()
        dbt_col1 = {
            "ssn": {
                "name": "ssn",
                "governance_tags": ["my-project/sensitive:ssn"],
            }
        }
        updated1 = adapter._update_column_dict(bq_col1, dbt_col1)
        self.assertEqual(
            updated1["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/sensitive": "ssn"}},
        )

        # Test data_governance_tag alias
        bq_col2 = SchemaField("phone", "STRING").to_api_repr()
        dbt_col2 = {
            "phone": {
                "name": "phone",
                "data_governance_tag": {"my-project/pii": "phone_number"},
            }
        }
        updated2 = adapter._update_column_dict(bq_col2, dbt_col2)
        self.assertEqual(
            updated2["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/pii": "phone_number"}},
        )

    def test_update_column_dict_nested_struct(self):
        adapter = object.__new__(BigQueryAdapter)

        nested_schema = SchemaField(
            "user_info",
            "RECORD",
            fields=[
                SchemaField("id", "INTEGER"),
                SchemaField("email", "STRING"),
            ],
        ).to_api_repr()

        dbt_columns = {
            "user_info": {"name": "user_info", "description": "User info struct"},
            "user_info.id": {"name": "user_info.id", "description": "User ID"},
            "user_info.email": {
                "name": "user_info.email",
                "description": "User email address",
                "data_governance_tags": {"my-project/pii": "email"},
            },
        }

        updated = adapter._update_column_dict(nested_schema, dbt_columns)

        self.assertEqual(updated["name"], "user_info")
        self.assertEqual(updated["description"], "User info struct")
        self.assertNotIn("dataGovernanceTagsInfo", updated)

        # Subfield: id
        id_field = updated["fields"][0]
        self.assertEqual(id_field["name"], "id")
        self.assertEqual(id_field["description"], "User ID")
        self.assertEqual(id_field["dataGovernanceTagsInfo"], {"dataGovernanceTags": {}})

        # Subfield: email
        email_field = updated["fields"][1]
        self.assertEqual(email_field["name"], "email")
        self.assertEqual(email_field["description"], "User email address")
        self.assertEqual(
            email_field["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/pii": "email"}},
        )

        # Roundtrip to SchemaField
        sf = SchemaField.from_api_repr(updated)
        self.assertEqual(len(sf.fields), 2)
        self.assertEqual(
            sf.fields[1].to_api_repr()["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/pii": "email"}},
        )

    def test_update_columns_end_to_end(self):
        adapter = object.__new__(BigQueryAdapter)
        mock_connections = MagicMock()
        mock_conn = MagicMock()
        mock_client = MagicMock()
        mock_conn.handle = mock_client
        mock_connections.get_thread_connection.return_value = mock_conn

        dataset_ref = DatasetReference("my_project", "my_dataset")
        table_ref = TableReference(dataset_ref, "my_table")
        mock_connections.table_ref.return_value = table_ref

        existing_table = BigQueryTable(
            table_ref,
            schema=[
                SchemaField("id", "INTEGER"),
                SchemaField("email", "STRING"),
            ],
        )
        mock_client.get_table.return_value = existing_table
        adapter.connections = mock_connections

        relation = BigQueryRelation.create(
            database="my_project",
            schema="my_dataset",
            identifier="my_table",
        )

        columns = {
            "email": {
                "name": "email",
                "description": "User email",
                "data_governance_tags": {"my-project/pii": "confidential"},
            }
        }

        adapter.update_columns(relation, columns)

        mock_client.update_table.assert_called_once()
        call_args = mock_client.update_table.call_args
        updated_table = call_args[0][0]
        updated_fields = call_args[0][1]

        self.assertEqual(updated_fields, ["schema"])
        email_field = [f for f in updated_table.schema if f.name == "email"][0]
        self.assertEqual(email_field.description, "User email")
        self.assertEqual(
            email_field.to_api_repr()["dataGovernanceTagsInfo"],
            {"dataGovernanceTags": {"my-project/pii": "confidential"}},
        )
