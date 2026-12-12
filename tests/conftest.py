import os

os.environ["BRAIN_PLUGIN_NO_TIMER"] = "1"         # the routine timer runs only in the real plugin
os.environ.pop("BRAIN_PLUGIN_TESTING", None)
