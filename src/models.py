"""Shapes of what the agent may hand to the app. Tool schemas come from these."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Mode = Literal["chat", "brainstorm"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(Strict):
    concept: Text = Field(description="The thinker's own concept, e.g. 'Circle of Safety'")
    work: Text = Field(description="Book or talk it comes from, with year")
    url: str | None = Field(description="Exact URL from a search result in this conversation, or null")


class Reading(Strict):
    title: Text
    url: str = Field(description="Exact URL from a search result in this conversation")


class Question(Strict):
    question: Text = Field(description="One short question")


class Recommendation(Strict):
    headline: Text = Field(description="The recommendation in one sentence")
    body: Text = Field(description="Two to four short paragraphs, one merged voice, concrete")
    first_step: Text = Field(description="Something to do this week")
    sinek: Citation
    brown: Citation
    further_reading: list[Reading]
    user_asked_to_skip: bool = Field(description="True only if the manager asked to skip the questions")


class Idea(Strict):
    kind: Literal["idea", "reframe", "provocation", "next_action"]
    theme: Text = Field(description="Short theme shared by related ideas")
    title: Text = Field(description="The idea in a few words")
    text: Text = Field(description="One to three sentences, one merged voice")
    sinek: Citation
    brown: Citation


class Ideas(Strict):
    ideas: list[Idea]
    further_reading: list[Reading]
    closing: Text = Field(description="One sentence inviting the manager to go deeper on one idea")
