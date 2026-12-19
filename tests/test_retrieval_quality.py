import os
import tempfile
import unittest
import uuid

from agents import query_agent, sandbox_agent
from agents.extraction_agent import (
    _audio_direction,
    _best_block,
    _candidate_audio_direction,
    _module_path,
    _required_concept_groups,
)


class QueryKeywordTests(unittest.TestCase):
    def test_speech_to_text_searches_keep_the_requested_direction(self):
        keywords = query_agent._search_keywords("speech to text", "speech to text", [])
        self.assertIn("audio transcription", keywords)
        self.assertEqual(_audio_direction(" ".join(keywords)), "speech_to_text")
        self.assertIn(
            "speech recognition",
            query_agent._search_keywords("speech-to-text", "speech-to-text", []),
        )

    def test_calculator_search_uses_broad_repository_terms(self):
        keywords = query_agent._search_keywords("calculator", "calculator", [])
        self.assertEqual(len(keywords), 3)
        self.assertTrue(any("calculator" in phrase for phrase in keywords))


class ExtractionRelevanceTests(unittest.TestCase):
    def test_generic_function_is_found_from_its_implementation(self):
        source = "def process(values):\n    return sorted(values)\n"
        found = _best_block(
            source,
            {"sort", "sorted", "numbers"},
            minimum_score=1,
            file_path="helpers/sort_numbers.py",
        )
        self.assertIsNotNone(found)
        self.assertEqual(found[0], "process")

    def test_multi_step_request_requires_both_operations(self):
        wanted = {"sort", "sorted", "numbers", "sum", "add"}
        request = "sort and add numbers; sort numbers python; sum list python"
        self.assertEqual(len(_required_concept_groups(request)), 2)
        sort_only = "def sort_numbers(numbers):\n    return sorted(numbers)\n"
        both = "def sort_and_add(numbers):\n    ordered = sorted(numbers)\n    return ordered, sum(ordered)\n"
        self.assertIsNone(_best_block(sort_only, wanted, request_text=request))
        self.assertIsNotNone(_best_block(both, wanted, request_text=request))

    def test_speech_direction_does_not_accept_text_to_speech(self):
        self.assertEqual(_audio_direction("speech to text"), "speech_to_text")
        self.assertEqual(_audio_direction("text_to_speech.py"), "text_to_speech")
        wrong = "def optimize_memory(model):\n    return model\n"
        self.assertIsNone(_candidate_audio_direction(
            "scripts/speech_recognition/oomptimizer.py", "optimize_memory", wrong
        ))
        self.assertEqual(_candidate_audio_direction(
            "src/audio.py", "process", "def process(audio): return recognizer.transcribe(audio)"
        ), "speech_to_text")
        imported_asr_only = (
            "from nemo.collections.asr import models\n\n"
            "def optimize_memory(model):\n    return model\n"
        )
        found = _best_block(
            imported_asr_only,
            {"speech", "recognition", "audio", "text", "memory"},
            minimum_score=1,
            file_path="scripts/speech_recognition/oomptimizer.py",
        )
        self.assertIsNotNone(found)
        self.assertIsNone(_candidate_audio_direction(
            "scripts/speech_recognition/oomptimizer.py", found[0], found[3]
        ))

    def test_import_resolver_index_finds_nested_package_paths(self):
        index = {"helpers.py": ["src/app/managers/helpers.py"]}
        self.assertEqual(
            _module_path("app.managers.helpers", 0, "src/app/routes.py", index),
            "src/app/managers/helpers.py",
        )


class SandboxTests(unittest.TestCase):
    def test_runs_a_small_assertion_in_the_isolated_process(self):
        ok, message = sandbox_agent.smoke_test(
            "def add(a, b):\n    return a + b\nassert add(2, 3) == 5\n"
        )
        self.assertTrue(ok, message)

    def test_network_access_is_blocked(self):
        ok, message = sandbox_agent.smoke_test(
            "import socket\nsocket.socket()\n"
        )
        self.assertFalse(ok)
        self.assertIn("sandbox blocked", message.lower())

    def test_writes_outside_the_temporary_folder_are_blocked(self):
        target = os.path.join(tempfile.gettempdir(), f"codescout_probe_{uuid.uuid4().hex}.txt")
        try:
            ok, message = sandbox_agent.smoke_test(
                f"open({target!r}, 'w', encoding='utf-8').write('blocked')\n"
            )
            self.assertFalse(ok)
            self.assertIn("sandbox blocked", message.lower())
            self.assertFalse(os.path.exists(target))
        finally:
            if os.path.exists(target):
                os.remove(target)


if __name__ == "__main__":
    unittest.main()
