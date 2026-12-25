import os
from typing import List, Optional, Union

from ._naming import check_name
from ._resource import Resource
from ._utils import check_schema
from .client import DOCUMENT_PARSE_FORMATS
from .robot import Robot
from .types import DocumentFormat, JsonSchema, LLMProvider

FileInput = Union[str, os.PathLike, bytes]


class Documents(Resource):
    """Robots that read files instead of web pages: PDF, DOCX, XLSX, CSV, JPG and PNG."""

    robot_types = ("doc-extract", "doc-parse")

    async def extract(
        self,
        name: str,
        file: FileInput,
        prompt: str,
        *,
        file_name: Optional[str] = None,
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        schema: Optional[JsonSchema] = None,
        save_as_job: Optional[bool] = None,
    ) -> Robot:
        """Create a robot that pulls the data described by ``prompt`` out of a file.

        :param file: A path, the file's bytes (then pass ``file_name`` so the
            type can be detected, e.g. ``"invoice.pdf"``), or a public http(s)
            URL that the server downloads.
        :param name: Robot name, as shown in Maxun.
        :param llm_*: Self-hosted Maxun only (required there). Leave unset on Maxun Cloud.
        :param schema: A JSON Schema dict (an object at the root) for the
            extracted data, used as-is instead of a schema inferred from the prompt.
        :param save_as_job: Maxun Cloud: keep the robot in your robots list. Left
            out (or False), it is a one-time run until you call ``robot.save_as_job()``.
        """
        name = check_name(name, "maxun.documents.extract(name, file, prompt)")
        schema = check_schema(schema)
        if not prompt or not prompt.strip():
            raise ValueError("prompt is required")
        body = await self.client.create_document_extract_robot(
            file, prompt, robot_name=name, llm_provider=llm_provider, llm_model=llm_model,
            llm_api_key=llm_api_key, llm_base_url=llm_base_url, file_name=file_name, schema=schema,
            save_as_job=save_as_job,
        )
        return Robot(self.client, body["data"])

    async def parse(
        self,
        name: str,
        file: FileInput,
        *,
        formats: Optional[List[DocumentFormat]] = None,
        file_name: Optional[str] = None,
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        save_as_job: Optional[bool] = None,
    ) -> Robot:
        """Create a robot that converts a file to markdown, html, links and/or a summary.

        :param file: A path, bytes or a public http(s) URL.
        :param formats: Any of markdown, html, links, summary. Defaults to all four.
        :param llm_*: Self-hosted Maxun only, needed for ``summary``.
        :param save_as_job: Maxun Cloud: keep the robot in your robots list. Left
            out (or False), it is a one-time run until you call ``robot.save_as_job()``.
        """
        name = check_name(name, "maxun.documents.parse(name, file, ...)")
        body = await self.client.create_document_parse_robot(
            file, formats, robot_name=name, file_name=file_name, llm_provider=llm_provider,
            llm_model=llm_model, llm_api_key=llm_api_key, llm_base_url=llm_base_url,
            save_as_job=save_as_job,
        )
        return Robot(self.client, body["data"])


__all__ = ["Documents", "DOCUMENT_PARSE_FORMATS"]
