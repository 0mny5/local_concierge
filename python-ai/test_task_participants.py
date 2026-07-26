from main import normalize_target, parsed_from_dict
import unittest


ORIGINAL = "\u571f\u65e5\u3067\u5de5\u85e4\u3055\u3093 \u9577\u8c37\u5ddd\u3055\u3093\u306b\u30a2\u30d7\u30ea\u4f7f\u3063\u3066\u3082\u3089\u3046"
ORIGINAL_JOINED = "\u571f\u65e5\u3067\u5de5\u85e4\u3055\u3093\u9577\u8c37\u5ddd\u3055\u3093\u306b\u30a2\u30d7\u30ea\u4f7f\u3063\u3066\u3082\u3089\u3046"
TARGET = "\u5de5\u85e4\u3055\u3093 \u9577\u8c37\u5ddd\u3055\u3093"
TITLE = "\u30a2\u30d7\u30ea\u4f7f\u3063\u3066\u3082\u3089\u3046"


class TaskParticipantParsingTest(unittest.TestCase):
    def test_people_are_extracted_to_target_from_original_input(self):
        parsed = parsed_from_dict(
            {
                "type": "task",
                "title": TITLE,
                "due_date": "",
            },
            ORIGINAL,
            "test",
        )

        self.assertEqual(parsed.title, ORIGINAL)
        self.assertEqual(parsed.target, TARGET)

    def test_target_can_be_extracted_from_original_input(self):
        self.assertEqual(normalize_target("", ORIGINAL), TARGET)

    def test_target_can_be_extracted_without_spaces_between_names(self):
        self.assertEqual(normalize_target("", ORIGINAL_JOINED), TARGET)

    def test_target_field_wins_when_llm_sets_it(self):
        parsed = parsed_from_dict(
            {
                "type": "task",
                "title": TITLE,
                "target": TARGET,
            },
            ORIGINAL,
            "test",
        )

        self.assertEqual(parsed.title, ORIGINAL)
        self.assertEqual(parsed.target, TARGET)


if __name__ == "__main__":
    unittest.main()
