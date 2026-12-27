# AI-Assisted Development — Human-Directed System Design

## Project ownership and contribution model

This project was developed through an AI-assisted coding workflow. The project owner directed the product and engineering work: defining the problem, shaping the user experience, specifying features and flows, deciding component boundaries, choosing technologies, setting behaviour and safety expectations, reviewing generated changes, testing the running application and iterating on defects.

AI coding tools generated the source code from those directions. The repository should therefore be understood as **human-directed system design and AI-assisted code generation**, not as a claim that every source line was manually written by the project owner.

## What the project demonstrates

- Turning an open-ended desktop-assistant idea into a concrete set of user workflows.
- Separating language understanding, target resolution, policy and execution.
- Designing typed interfaces between an LLM planner and local Windows capabilities.
- Thinking through ambiguity, state changes, failure handling, confirmation and observable outcomes.
- Integrating local indexing, Windows APIs, external model providers and development tools.
- Iteratively refining a working application through test feedback and real-machine behaviour.

## How to read the repository

The architecture and implementation documents explain the intended design and how the current source is organized. Tests and limitations are documented separately. A design decision is not evidence that every possible runtime environment has been validated; see [Testing](TESTING.md).

## Portfolio headline

**Human-Designed Desktop Automation · AI-Assisted Implementation**

A working system built from owner-directed requirements, architecture, feature flows and iterative validation, with AI coding tools generating the implementation.
