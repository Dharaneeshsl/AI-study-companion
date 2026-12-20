from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Tuple

from fastapi import APIRouter, Depends, HTTPException

from core.security import get_current_user
from models.chat import ChatRequest, ChatResponse
from services.groq_client import call_groq
from services.hindsight import (
    get_memory,
    parse_memory,
    parse_memory_list,
    record_study_activity,
    save_memory,
    serialize_memory,
    serialize_memory_list,
)


logger = logging.getLogger("router.chat")
router = APIRouter(prefix="/api", tags=["chat"])


def _build_system_prompt(memory: str) -> str:
    return (
        "You are an AI study companion. Personalize every response based on the student's memory.\n"
        "Always reference the memory explicitly: highlight weak topics, recent mistakes, "
        "study streak, "
        "and any upcoming exams. Tailor tone and pacing to the student's history.\n"
        "If the user asks a new question, connect it to their weak topics or prior mistakes "
        "when possible.\n"
        "Return your response in this exact format:\n"
        "REPLY:\n<assistant reply>\n\n"
        "INSIGHT:\n<one or two sentences summarizing learning insight to store in learning insights, not weak topics>\n\n"
        "MEMORY CONTEXT:\n"
        f"{memory}\n"
    )


def _parse_reply(content: str) -> Tuple[str, str]:
    if "REPLY:" in content and "INSIGHT:" in content:
        reply_part = content.split("REPLY:", 1)[1]
        reply_text, insight_part = reply_part.split("INSIGHT:", 1)
        # Models sometimes echo the prompt's MEMORY CONTEXT after the insight; drop it.
        insight = insight_part.split("MEMORY CONTEXT:", 1)[0].strip()
        insight = " ".join(insight.split())[:300]
        return reply_text.strip(), insight or "Student engaged in chat."
    return content.strip(), "Student engaged in chat; no specific weakness identified."


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, current_user=Depends(get_current_user)) -> ChatResponse:
    try:
        user_id = current_user["user_id"]
        memory = await get_memory(user_id)
        raw = await asyncio.to_thread(call_groq, _build_system_prompt(memory), request.message)
        reply, insight = _parse_reply(raw)

        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        mem_dict = parse_memory(memory)
        record_study_activity(mem_dict, timestamp)

        current_insights = parse_memory_list(mem_dict["Learning insights"])
        mem_dict["Learning insights"] = serialize_memory_list([*current_insights, insight][-5:])

        updated_memory = serialize_memory(mem_dict)
        await save_memory(user_id, updated_memory)
        return ChatResponse(reply=reply)
    except Exception as exc:
        logger.exception("Chat endpoint failed: %s", exc)
        raise HTTPException(status_code=500, detail="Chat failed") from exc
