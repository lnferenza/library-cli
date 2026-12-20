"""The loop: the model asks for a tool, we run it, until it answers."""
import datetime
import json
import os
import re
import urllib.request

WITH_BOOKS = """You answer questions. You also have a small library, with tools to search and read it.

{books}

You decide: if you are sure you know the answer, answer directly.
If you are not sure, search the library, then read the right page or section.
Section numbers are not chapter numbers: to find a chapter, figure, example or exercise, search for its words.
Use calc for every calculation.
End with the answer. If you used the library, give the source as: book number, page number.
Never name a book as a source unless you read it with a tool here."""

NO_BOOKS = "You answer questions. Give the answer and a short explanation."


def ollama_host():
    """Ollama's address: OLLAMA_HOST as Ollama itself reads it, else the default port."""
    host = os.environ.get("OLLAMA_HOST", "localhost:11434").replace("0.0.0.0", "localhost").rstrip("/")
    return host if "://" in host else "http://" + host


def ollama_chat(model, think=False, num_ctx=16384):
    host = ollama_host()

    def chat(messages, tools):
        body = {"model": model, "messages": messages, "tools": tools, "stream": False, "think": think,
                "options": {"temperature": 0, "seed": 1, "num_ctx": num_ctx}}
        request = urllib.request.Request(host + "/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=900) as response:
            return json.load(response)["message"]

    return chat


def _text(message):
    # some models leave out the opening <think> tag
    return re.sub(r"^.*</think>", "", message.get("content") or "", flags=re.S).strip()


def ask(question, chat, toolbox, on_event=None, max_steps=20, today=None):
    """toolbox=None means closed book."""
    emit = on_event or (lambda event: None)
    if toolbox is None:
        system = NO_BOOKS
    elif hasattr(toolbox, "prompt"):
        system = toolbox.prompt()
    else:
        system = WITH_BOOKS.format(books=toolbox.run("books", {}))
    system += f"\nToday is {today or datetime.date.today().isoformat()}."
    tools = toolbox.schemas() if toolbox else []
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    emit({"type": "question", "text": question})

    seen = set()
    for _ in range(max_steps if toolbox else 0):
        reply = chat(messages, tools)
        messages.append(reply)
        calls = reply.get("tool_calls")
        if not calls:
            break
        for call in calls:
            name = call["function"]["name"]
            args = call["function"].get("arguments") or {}
            emit({"type": "tool_call", "name": name, "args": args})
            key = name + json.dumps(args, sort_keys=True)
            if key in seen:
                result = "You already did this. Try other words or another section, or answer now."
            else:
                result = toolbox.run(name, args)
            seen.add(key)
            emit({"type": "tool_result", "name": name, "text": result})
            messages.append({"role": "tool", "tool_name": name, "content": result})
    else:
        if toolbox:
            messages.append({"role": "user", "content": "Stop searching. Answer now with what you read. If you did not find the answer in the books, say you did not find it. Never invent a quote or a number."})
        reply = chat(messages, [])

    answer = _text(reply)
    emit({"type": "answer", "text": answer})
    return answer
