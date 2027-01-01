import ollama

from agents.coder import run_code_agent
from agents.digest import run_morning_digest
from agents.research import ask_research, index_documents
from core.llm import add_memory, chat_text, get_memory, load_config
from core.tts import speak
from skills.manager import install_skill, list_skills, load_enabled_skills

HELP = """
Commands:
  /digest               Run Morning Digest (Gmail + Calendar -> local spoken summary)
  /index                Index files in ./docs for local RAG research
  /research <question>  Search ./docs and answer with citations
  /code <task>          Run Code & Shell agent inside ./workspace
  /skill install <url>  Install a skill from a Git repository
  /skill list           List installed skills
  /remember <fact>      Save a fact to memory.txt
  /speak on|off         Toggle spoken responses
  /exit                 Quit
Or just type normally and Piri will route your request!
"""


def route_intent(config: dict, text: str) -> str:
    prompt = (
        "Classify the user request into ONE word: DIGEST, RESEARCH, CODE, or CHAT.\n"
        "- DIGEST: morning summary, emails, calendar, today's schedule\n"
        "- RESEARCH: local documents, PDFs, notes, citations\n"
        "- CODE: write code, run script, shell command, files\n"
        "- CHAT: general conversation or installed skill usage\n"
        f"Request: {text}\nLabel:"
    )
    label = chat_text(config["models"]["chat_model"], "Return only one label.", prompt, stream=False)
    for opt in ("DIGEST", "RESEARCH", "CODE", "CHAT"):
        if opt in label.upper():
            return opt
    return "CHAT"


def chat_with_skills(config: dict, text: str, spoken: bool) -> None:
    skills = load_enabled_skills()
    memories = get_memory(config)
    system = f"You are Piri, a private local AI assistant.\nUser memory:\n{memories}"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]

    resp = ollama.chat(
        model=config["models"]["chat_model"],
        messages=messages,
        tools=list(skills.values()) if skills else None,
    )
    if resp.message.tool_calls:
        messages.append(resp.message)
        for call in resp.message.tool_calls:
            fn = skills.get(call.function.name)
            out = fn(**(call.function.arguments or {})) if fn else "Skill not found."
            messages.append({"role": "tool", "content": str(out)})
        resp = ollama.chat(model=config["models"]["chat_model"], messages=messages)

    reply = resp.message.content
    print(f"\nPiri: {reply}")
    if spoken:
        speak(reply, config)


def main():
    config = load_config()
    spoken = config["tts"]["speak_by_default"]
    print(f"Piri Local Online | Chat: {config['models']['chat_model']} | Code: {config['models']['coder_model']}")
    print("Type /help for commands.")

    while True:
        try:
            user = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nPiri: Bye!")
            break
        if not user:
            continue
        if user in ("/exit", "/quit", "bye"):
            print("Piri: Bye!")
            break
        if user == "/help":
            print(HELP)
        elif user == "/digest":
            run_morning_digest(config, spoken=spoken)
        elif user == "/index":
            index_documents(config)
        elif user.startswith("/research "):
            ask_research(config, user[10:].strip())
        elif user.startswith("/code "):
            run_code_agent(config, user[6:].strip())
        elif user.startswith("/skill install "):
            print(install_skill(user[15:].strip()))
        elif user == "/skill list":
            print(list_skills())
        elif user.startswith("/remember "):
            print(add_memory(config, user[10:].strip()))
        elif user in ("/speak on", "/speak off"):
            spoken = user.endswith("on")
            print(f"Speech {'enabled' if spoken else 'muted'}.")
        else:
            intent = route_intent(config, user)
            if intent == "DIGEST":
                run_morning_digest(config, spoken=spoken)
            elif intent == "RESEARCH":
                ask_research(config, user)
            elif intent == "CODE":
                run_code_agent(config, user)
            else:
                chat_with_skills(config, user, spoken)


if __name__ == "__main__":
    main()