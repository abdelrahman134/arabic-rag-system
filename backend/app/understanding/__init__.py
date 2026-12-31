"""One understanding step for every question (Phase 33).

question + previous meaning -> :class:`~app.understanding.meaning.Meaning` (validated JSON)
-> entities resolved against the permitted tables -> parameterised read-only DuckDB
-> checked -> direct answer in the user's language.

The LLM only fills in the Meaning. It never writes a number, a SQL statement or a role.
"""
