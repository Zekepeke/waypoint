"""What a file the traveler shared in this conversation says: the items found in it and a page of its text, for
questions the short block under their message doesn't answer ("what's the address on that ticket?")."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, Field

from trip_assistant.attachments.render import item_line
from trip_assistant.tools.read.itinerary import _plain
from trip_assistant.tools.registry import Tool, ToolContext

PAGE_CHARS = 1600  # with the items, under the registry's result cap


class SharedFileArgs(BaseModel):
    file: str = Field(min_length=1, max_length=200, description="The file's file_id, or its name.")
    offset: int = Field(default=0, ge=0, description="Where in its text to start (next_offset from the last page).")


class ReadSharedFile(Tool[SharedFileArgs]):
    name = "read_shared_file"
    description = "Read a file the traveler shared in this conversation: what was found in it and its text, a page at a time."
    args_model = SharedFileArgs

    def label(self, args: SharedFileArgs) -> str:
        return "Reading the shared file"

    async def run(self, args: SharedFileArgs, ctx: ToolContext) -> Mapping[str, object]:
        file_id = next((f.id for f in ctx.shared_files.values()
                        if f.id == args.file or _plain(f.filename) == _plain(args.file)), None)
        if file_id is None:
            names = [f.filename for f in ctx.shared_files.values()]
            return {"found": False, "note": f"No file '{args.file}' was shared in this conversation."
                    + (f" Shared: {', '.join(names)}." if names else "")}
        attachment = await ctx.load_attachment(file_id) if ctx.load_attachment else None
        if attachment is None:
            return {"found": False, "note": "That file can't be read any more."}
        start = min(args.offset, len(attachment.text))
        page = attachment.text[start:start + PAGE_CHARS]
        out: dict[str, object] = {"found": True, "file": attachment.filename, "kind": attachment.kind}
        if start == 0 and attachment.items:
            out["items"] = [item_line(i, ctx.trip.start_date, ctx.trip.end_date) for i in attachment.items]
        if attachment.note:
            out["note"] = attachment.note
        out["text"] = page or ("(no text)" if not attachment.text else "(end of text)")
        if start + PAGE_CHARS < len(attachment.text):
            out["next_offset"] = start + PAGE_CHARS
        return out
