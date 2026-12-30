"""The colours of the window and the report. Orange is always the processor, blue always the graphics card;
everything else is grey, so that colour says which part it is about. Both pairs pass a colour-blindness check."""

LIGHT = {"ground": "#ffffff", "hover": "#f3f3f2", "line": "#e2e2e0", "track": "#ecebea", "mute": "#a3a3a0",
         "ink": "#1a1a1a", "soft": "#646462", "cpu": "#d2601a", "gpu": "#2a6fb8", "bad": "#c62f2f", "warn": "#a86b00"}
DARK = {"ground": "#1c1c1c", "hover": "#272727", "line": "#333333", "track": "#303030", "mute": "#7d7d7d",
        "ink": "#ededed", "soft": "#a3a3a3", "cpu": "#e0763a", "gpu": "#4a94dd", "bad": "#e5605e", "warn": "#e0a53a"}

# what a finding asks of the user
WORD = {"bad": "Fix before playing", "warn": "Worth changing", "info": "Good to know", "ok": "Fine", "wait": ""}
LATER = dict(WORD, bad="Worth fixing")                  # the same during a game and after it
