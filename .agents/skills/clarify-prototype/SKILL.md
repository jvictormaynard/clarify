---
name: clarify-prototype
description: "Build an isolated experiment to answer a specific state, interaction, or UI design question."
---

# Prototype one Clarify decision

State the question and the observable result that settles it. Use a Python
harness for lifecycle or domain behavior and React for Settings, pill and dock
questions. An HTML simulator can illustrate a state machine but cannot validate
Windows interaction. Use fake providers and temporary data outside the
repository, and do not wire the prototype into a runtime entry point. Move only
a proven product change into the delivered diff.
