import json
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from models.chat import ChatRequest
from models.quiz import QuizAnswer, QuizRequest, QuizSubmitRequest
from models.study_plan import StudyPlanRequest
from routers import chat as chat_router
from routers import quiz as quiz_router
from routers import study_plan as study_plan_router
from services.hindsight import DEFAULT_MEMORY, parse_list_value, parse_memory

USER = {"user_id": "507f1f77bcf86cd799439011", "username": "student"}

QUIZ_JSON = json.dumps(
    {
        "questions": [
            {
                "id": f"q{i}",
                "question": f"What is {i} + {i}?",
                "options": [str(i * 2), "0", "1", "99"],
                "answer": str(i * 2),
                "explanation": "Addition.",
                "topic": "Arithmetic",
            }
            for i in range(1, 6)
        ]
    }
)


class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_stores_insight_and_starts_streak(self):
        saved = AsyncMock()
        with patch.object(chat_router, "get_memory", AsyncMock(return_value=DEFAULT_MEMORY)), \
                patch.object(chat_router, "save_memory", saved), \
                patch.object(chat_router, "call_groq", return_value="REPLY:\nHi there\n\nINSIGHT:\nLikes algebra"):
            response = await chat_router.chat(ChatRequest(message="help"), current_user=USER)

        self.assertEqual(response.reply, "Hi there")
        memory = parse_memory(saved.await_args.args[1])
        self.assertEqual(parse_list_value(memory["Learning insights"]), ["Likes algebra"])
        self.assertEqual(parse_list_value(memory["Student weak topics"]), [])
        self.assertEqual(memory["Study streak"], "1 days")

    def test_chat_insight_drops_echoed_memory_context(self):
        reply, insight = chat_router._parse_reply(
            "REPLY:\nAnswer\n\nINSIGHT:\nUses examples\n\nMEMORY CONTEXT:\nStudy streak: 1 days"
        )
        self.assertEqual((reply, insight), ("Answer", "Uses examples"))

    async def test_quiz_generate_uses_groq_questions(self):
        with patch.object(quiz_router, "get_memory", AsyncMock(return_value=DEFAULT_MEMORY)), \
                patch.object(quiz_router, "call_groq", return_value=QUIZ_JSON) as groq:
            response = await quiz_router.generate_quiz(QuizRequest(subject="Maths"), current_user=USER)

        groq.assert_called_once()
        self.assertEqual(len(response.questions), 5)
        self.assertEqual(response.questions[0].question, "What is 1 + 1?")

    async def test_quiz_generate_falls_back_on_bad_json(self):
        with patch.object(quiz_router, "get_memory", AsyncMock(return_value=DEFAULT_MEMORY)), \
                patch.object(quiz_router, "call_groq", return_value="not json"):
            response = await quiz_router.generate_quiz(QuizRequest(subject="Maths"), current_user=USER)
        self.assertEqual(len(response.questions), 5)

    async def test_quiz_submit_scores_and_records_mistakes(self):
        answers = [
            QuizAnswer(id="q1", selected="2", correct="2", question="1+1", explanation="", topic="Add"),
            QuizAnswer(id="q2", selected="5", correct="4", question="2+2", explanation="", topic="Add"),
        ]
        saved = AsyncMock()
        with patch.object(quiz_router, "get_memory", AsyncMock(return_value=DEFAULT_MEMORY)), \
                patch.object(quiz_router, "save_memory", saved):
            result = await quiz_router.submit_quiz(
                QuizSubmitRequest(subject="Maths", answers=answers), current_user=USER
            )

        self.assertEqual((result.score, result.total), (1, 2))
        memory = parse_memory(saved.await_args.args[1])
        self.assertEqual(len(parse_list_value(memory["Recent mistakes"])), 1)
        self.assertEqual(parse_list_value(memory["Subjects studied"]), ["Maths"])
        self.assertEqual(memory["Study streak"], "1 days")

    async def test_study_plan_parses_groq_plan(self):
        plan = json.dumps({"plan": [{"day": "Monday", "sessions": [
            {"subject": "Maths", "time": "6-7 PM", "focus": "Algebra"}]}]})
        with patch.object(study_plan_router, "get_memory", AsyncMock(return_value=DEFAULT_MEMORY)), \
                patch.object(study_plan_router, "call_groq", return_value=plan):
            response = await study_plan_router.generate_plan(StudyPlanRequest(), current_user=USER)
        self.assertEqual(response.plan[0].sessions[0].focus, "Algebra")


if __name__ == "__main__":
    unittest.main()
