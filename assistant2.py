import os
import asyncio
import smtplib
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from email.mime.text import MIMEText
from livekit import api as lkapi

from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    RunContext,
    WorkerOptions,
    cli,
    function_tool,
)
LIVEKIT_API_KEY="...."
LIVEKIT_API_SECRET="...."
from livekit.plugins import silero, cartesia, groq
import ollama  # 👈 switched from groq to ollama

# Load env vars
load_dotenv(dotenv_path=".env.local")

SUPPORT_EMAIL = "...."       # address that should receive escalations
SMTP_HOST = "...."
SMTP_PORT = "...."
SMTP_USER = "...."      # the sender Gmail
SMTP_PASS = "...."                # Gmail App Password
LIVEKIT_DOMAIN = "...." 

CURRENT_ROOM = None  # store room name for escalation


# ✅ Wrapper class for Ollama
class OllamaLLM:
    def __init__(self, model="llama3"):
        self.model = model

    async def generate(self, prompt: str, stop=None, stream=False):
        """
        Full interface compatible with LiveKit AgentSession.
        - stop: list of stop tokens (ignored for now)
        - stream: if True, yields tokens (optional)
        """
        # Ollama chat is blocking, so run in thread
        response = await asyncio.to_thread(
            lambda: ollama.chat(
                model=self.model,
                messages=[{"role": "user", "content": prompt}]
            )
        )
        return response["message"]["content"]


# --- Escalation Tool ---
@function_tool
async def escalate_to_human(context, issue: str, customer: str = "Unknown"):
    """Escalate to human support by sending an email with a valid LiveKit join link."""
    try:
        global CURRENT_ROOM
        room_name = CURRENT_ROOM or "support-room"

        # ✅ Generate a proper LiveKit join token
        at = lkapi.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET, identity="human_support")

        # Create a VideoGrant for the room
        video_grant = lkapi.VideoGrant(
            room=room_name,
            room_join=True,
            can_publish=True,
            can_subscribe=True,
        )

        # Assign the grant to the AccessToken
        at.video_grants = [video_grant]

        # Get the JWT token
        join_token = at.to_jwt()

        # ✅ Construct join link
        room_url = f"https://{LIVEKIT_DOMAIN}/join?room={room_name}&token={join_token}"

        subject = "🚨 Escalation Required: Customer issue"
        body = f"""
A customer needs human assistance.

Customer: {customer}
Issue: {issue}

👉 Click here to join the LiveKit support room:
{room_url}
"""

        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = SMTP_USER
        msg["To"] = SUPPORT_EMAIL

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)

        print("✅ Escalation email sent successfully")
        return {"status": "escalated", "notified": SUPPORT_EMAIL, "room_url": room_url}

    except Exception as e:
        print("❌ Escalation failed:", str(e))
        return {"error": str(e)}
    

# --- SQLite DB ---
DB_URL = os.getenv("DB_URL", "sqlite:///support.db")
engine = create_engine(DB_URL, future=True)

# Ensure DB schema
with engine.begin() as conn:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer TEXT NOT NULL,
            issue TEXT NOT NULL,
            status TEXT NOT NULL
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS remarks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer TEXT NOT NULL,
            remark TEXT NOT NULL,
            rating INTEGER CHECK(rating >= 1 AND rating <= 5),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """))


# --- DB Tools ---
@function_tool
async def lookup_ticket(context: RunContext, issue: str):
    """Look up customer support ticket details from the database by issue text (partial match)."""
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("SELECT * FROM tickets WHERE issue LIKE :issue ORDER BY id DESC LIMIT 1"),
                {"issue": f"%{issue}%"}
            ).fetchone()

            if result:
                return {
                    "ticket_id": result.id,
                    "customer": result.customer,
                    "issue": result.issue,
                    "status": result.status
                }
            else:
                return {"error": f"No ticket found matching issue '{issue}'"}
    except Exception as e:
        return {"error": str(e)}


@function_tool
async def resolve_ticket(context: RunContext, issue: str):
    """Mark a ticket as solved based on the issue text."""
    try:
        with engine.begin() as conn:
            result = conn.execute(
                text("SELECT * FROM tickets WHERE issue LIKE :issue ORDER BY id DESC LIMIT 1"),
                {"issue": f"%{issue}%"}
            ).fetchone()

            if not result:
                return {"error": f"No open ticket found for issue '{issue}'"}

            conn.execute(
                text("UPDATE tickets SET status = 'solved' WHERE id = :tid"),
                {"tid": result.id}
            )

        return {
            "status": "solved",
            "ticket_id": result.id,
            "customer": result.customer,
            "issue": result.issue
        }

    except Exception as e:
        return {"error": str(e)}


@function_tool
async def create_ticket(context: RunContext, customer: str, issue: str):
    """Create a new support ticket in the database."""
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO tickets (customer, issue, status) VALUES (:c, :i, 'open')"),
                {"c": customer, "i": issue}
            )

            result = conn.execute(
                text("SELECT id FROM tickets ORDER BY id DESC LIMIT 1")
            ).fetchone()

        return {
            "status": "created",
            "ticket_id": result.id if result else None,
            "customer": customer,
            "issue": issue
        }

    except Exception as e:
        return {"error": str(e)}


# --- Remarks Tool ---
@function_tool
async def store_remark(context: RunContext, customer: str, remark: str, rating: int = 5):
    """Store a user remark/suggestion with a rating (1–5)."""
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO remarks (customer, remark, rating) VALUES (:c, :r, :rt)"),
                {"c": customer, "r": remark, "rt": rating}
            )

            result = conn.execute(
                text("SELECT id FROM remarks ORDER BY id DESC LIMIT 1")
            ).fetchone()

        return {
            "status": "stored",
            "remark_id": result.id if result else None,
            "customer": customer,
            "remark": remark,
            "rating": rating
        }
    except Exception as e:
        return {"error": str(e)}


# --- LiveKit Entrypoint ---
async def entrypoint(ctx: JobContext):
    global CURRENT_ROOM
    await ctx.connect()
    CURRENT_ROOM = ctx.room.name  # ✅ store room name for escalation

    agent = Agent(
        instructions="""
        You are a customer support AI agent.
        - Use `lookup_ticket` to check ticket status.
        - Use `create_ticket` for new issues.
        - If user confirms their issue is resolved, call `resolve_ticket`.
        - If user is unhappy or problem is unresolved, call `escalate_to_human`.
        - If user gives any suggestion, feedback, or remark, call `store_remark`.
        """,
        tools=[lookup_ticket, create_ticket, resolve_ticket, escalate_to_human, store_remark],
    )

    session = AgentSession(
        vad=silero.VAD.load(),
        stt=groq.STT(),  # still using groq for STT
        llm=groq.LLM(model="openai/gpt-oss-20b"),  # can swap with Ollama if preferred
        tts=cartesia.TTS(model="sonic-english"),
    )

    await session.start(agent=agent, room=ctx.room)
    await session.generate_reply(
       instructions= "👋 Hello! I’m your support assistant. How can I help you today?"
    )


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
