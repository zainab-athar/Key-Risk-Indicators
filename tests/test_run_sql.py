"""Retargeting the schema files at the configured database.

The .sql files hardcode `kri_system`. Before this existed, setting KRI_DB_NAME to anything
else was SILENTLY IGNORED for schema creation: the Python loaders honoured the setting so
the library landed in the configured database, while the review and threshold tables were
created in `kri_system`. Half the schema in the wrong place, no error, and it only surfaced
later as "table doesn't exist" from a completely different command.

The regression that matters most is the one about prefixes. Without a trailing word-boundary
guard, a target named `kri_system_archive` matched the `kri_system` prefix and left
`_archive` dangling after the substitution, producing SQL that would not parse.
"""
import unittest

from stage0_data.run_sql import retarget_database, split_statements


class RetargetDatabase(unittest.TestCase):
    def test_create_database_is_retargeted(self):
        self.assertEqual(
            retarget_database("CREATE DATABASE IF NOT EXISTS kri_system;", "uc33"),
            "CREATE DATABASE IF NOT EXISTS `uc33`;")

    def test_use_is_retargeted(self):
        self.assertEqual(retarget_database("USE kri_system;", "uc33"), "USE `uc33`;")

    def test_a_backquoted_name_is_retargeted(self):
        self.assertEqual(retarget_database("USE `kri_system`;", "uc33"), "USE `uc33`;")

    def test_case_is_ignored(self):
        self.assertEqual(retarget_database("use KRI_SYSTEM;", "uc33"), "use `uc33`;")
        self.assertEqual(retarget_database("create database kri_system;", "uc33"),
                         "create database `uc33`;")

    def test_every_occurrence_in_a_file_is_retargeted(self):
        sql = ("CREATE DATABASE IF NOT EXISTS kri_system;\n"
               "USE kri_system;\n"
               "CREATE TABLE indicator (id INT);\n"
               "USE kri_system;\n")
        result = retarget_database(sql, "uc33")
        self.assertNotIn("kri_system", result)
        self.assertEqual(result.count("`uc33`"), 3)

    def test_the_configured_name_being_the_default_is_a_no_op(self):
        sql = "USE kri_system;"
        self.assertIs(retarget_database(sql, "kri_system"), sql)

    def test_an_empty_target_is_a_no_op_rather_than_producing_broken_sql(self):
        sql = "USE kri_system;"
        for target in ("", None):
            self.assertIs(retarget_database(sql, target), sql, f"target {target!r}")

    def test_a_target_that_extends_the_default_name_does_not_leave_a_dangling_suffix(self):
        # the real regression: `kri_system_archive` once became "`uc33`_archive"
        result = retarget_database("USE kri_system_archive;", "uc33")
        self.assertEqual(result, "USE kri_system_archive;",
                         "a different database name must not be rewritten at all")
        self.assertNotIn("`uc33`_archive", result)

    def test_table_and_column_names_containing_the_word_are_untouched(self):
        sql = ("CREATE TABLE kri_system_log (kri_system_id INT);\n"
               "INSERT INTO audit VALUES ('migrated from kri_system');\n")
        self.assertEqual(retarget_database(sql, "uc33"), sql,
                         "only the database-name statements may be rewritten")

    def test_a_qualified_reference_is_left_alone(self):
        # only CREATE DATABASE and USE are rewritten; a qualified table reference is not one
        sql = "SELECT * FROM kri_system.indicator;"
        self.assertEqual(retarget_database(sql, "uc33"), sql)


class SplitStatements(unittest.TestCase):
    def test_statements_are_split_on_semicolons(self):
        self.assertEqual(split_statements("SELECT 1; SELECT 2;"), ["SELECT 1", "SELECT 2"])

    def test_full_line_comments_are_dropped(self):
        self.assertEqual(split_statements("-- a comment\nSELECT 1;"), ["SELECT 1"])

    def test_trailing_comments_are_dropped(self):
        self.assertEqual(split_statements("SELECT 1;  -- why\n"), ["SELECT 1"])

    def test_blank_statements_are_not_returned(self):
        # a trailing semicolon or a stray blank line must not produce an empty statement
        # for the cursor to choke on
        self.assertEqual(split_statements("SELECT 1;;\n\n;"), ["SELECT 1"])

    def test_an_empty_file_yields_nothing(self):
        self.assertEqual(split_statements(""), [])
        self.assertEqual(split_statements("-- only a comment\n"), [])

    def test_a_multi_line_statement_is_kept_whole(self):
        statements = split_statements(
            "CREATE TABLE indicator (\n  id INT,\n  name VARCHAR(255)\n);")
        self.assertEqual(len(statements), 1)
        self.assertIn("name VARCHAR(255)", statements[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
