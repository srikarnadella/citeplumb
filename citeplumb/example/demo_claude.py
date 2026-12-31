#!/usr/bin/env python3
"""Stand-in for the claude CLI so the demo runs offline. Replies are scripted, not judged."""
import json
import sys

prompt = sys.stdin.read()
REPLIES = {
    "[okafor2031naps]": ("supported", "Participants who took a twenty-minute nap recalled significantly more words",
                         "The study reports better recall after a nap."),
    "[lindqvist2030sparse]": ("partly", "On write-heavy workloads we observed no measurable improvement.",
                              "The gain is for read-heavy workloads only, not every workload."),
    "[marlow2029trees]": ("not_supported", "counts bird species in city parks and does not measure temperature",
                          "The source is about birds and measures no temperatures."),
}
key = prompt.split("Judge the cited work with key ", 1)[1].split("]", 1)[0] + "]"
verdict, quote, reason = REPLIES.get(key, ("couldnt_check", "", "No scripted reply."))
print(json.dumps({"canned_demo": True, "is_error": False,
                  "result": json.dumps({"verdict": verdict, "quote": quote, "reason": reason})}))
