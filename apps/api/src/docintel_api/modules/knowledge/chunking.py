"""Chunking Engine - Production-quality document chunking strategies.

Sprint 4: Implements multiple chunking strategies for knowledge indexing.
Supports recursive, heading-aware, paragraph-aware, code-aware, table-aware,
markdown-aware, and slide-aware chunking.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Optional
from dataclasses import dataclass
from abc import ABC, abstractmethod

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


@dataclass
class Chunk:
    """Represents a chunk of document content."""

    chunk_id: str
    document_id: str
    version_id: Optional[str]
    parent_chunk_id: Optional[str]
    content: str
    chunk_type: str
    page_number: Optional[int]
    section: Optional[str]
    heading_path: list[str]
    chunk_order: int
    character_offset: int
    character_end: int
    token_count: Optional[int]
    overlap_tokens: int
    checksum_sha256: str
    metadata: dict[str, Any]


@dataclass
class PageSegment:
    """A single page (or paragraph for non-paged sources) of document text.

    Used to thread page-number information from the parser through to the
    chunker, so each produced chunk can carry ``page_number``. Without this
    the chunker has no way to know which page a span of text came from and
    every PDF chunk ends up with ``page_number=None``, which breaks
    page-citation rendering downstream.
    """
    page_number: Optional[int]
    text: str


@dataclass
class ChunkingConfig:
    """Configuration for chunking strategies."""

    chunk_type: str = "recursive"
    chunk_size: int = 1000
    chunk_overlap: int = 200
    page_aware: bool = True
    heading_aware: bool = True
    code_aware: bool = True
    table_aware: bool = True


class BaseChunker(ABC):
    """Abstract base class for chunking strategies."""

    def __init__(self, config: ChunkingConfig):
        self.config = config
        self.logger = get_logger(self.__class__.__name__)

    @abstractmethod
    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content into pieces.

        Args:
            content: Content to chunk
            document_id: Document ID
            version_id: Optional version ID

        Returns:
            List of chunks
        """
        pass


class RecursiveChunker(BaseChunker):
    """Recursive chunking based on delimiters.

    Tries different delimiters in order of preference to create meaningful chunks.
    """

    # Default delimiters in order of preference
    DEFAULT_DELIMITERS = [
        "\n\n\n",  # Triple newline
        "\n\n",    # Double newline (paragraph)
        "\n",      # Single newline
        ".",       # Sentence end
        " ",       # Space
        "",        # Character
    ]

    def chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str] = None,
        page_segments: Optional[list[PageSegment]] = None,
    ) -> list[Chunk]:
        """Chunk content using recursive delimiter splitting.

        ``page_segments`` carries per-page text from the parser. When
        supplied, each segment is chunked independently so every produced
        chunk inherits the right ``page_number``. When omitted (legacy or
        text-only callers) the chunker falls back to the old behaviour and
        produces ``page_number=None`` chunks — which is the bug this method
        exists to fix.
        """
        if not page_segments:
            return self._chunk_flat(content, document_id, version_id)

        chunks: list[Chunk] = []
        for seg in page_segments:
            if not seg.text or not seg.text.strip():
                continue
            self._recursive_chunk(
                content=seg.text,
                delimiters=self.DEFAULT_DELIMITERS,
                chunks=chunks,
                document_id=document_id,
                version_id=version_id,
                page_number=seg.page_number,
            )
        return chunks

    def _chunk_flat(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
    ) -> list[Chunk]:
        """Old single-blob chunking path. ``page_number`` will be None."""
        chunks: list[Chunk] = []
        self._recursive_chunk(
            content=content,
            delimiters=self.DEFAULT_DELIMITERS,
            chunks=chunks,
            document_id=document_id,
            version_id=version_id,
            page_number=None,
        )
        return chunks

    def _recursive_chunk(
        self,
        content: str,
        delimiters: list[str],
        chunks: list[Chunk],
        document_id: str,
        version_id: Optional[str],
        page_number: Optional[int] = None,
    ) -> None:
        """Recursively split content using delimiters."""
        if not content:
            return

        # If content is small enough, create a chunk
        if len(content) <= self.config.chunk_size:
            chunks.append(self._create_chunk(
                content=content,
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                page_number=page_number,
            ))
            return

        # Try to split with the next delimiter
        if delimiters:
            delimiter = delimiters[0]
            splits = content.split(delimiter)

            # Build chunks from splits
            current_chunk = ""
            for split in splits:
                # Add delimiter back to maintain content integrity
                test_chunk = current_chunk + split + delimiter if delimiter else current_chunk + split

                if len(test_chunk) <= self.config.chunk_size:
                    current_chunk = test_chunk
                else:
                    if current_chunk:
                        chunks.append(self._create_chunk(
                            content=current_chunk.rstrip(),
                            document_id=document_id,
                            version_id=version_id,
                            chunk_order=len(chunks),
                            page_number=page_number,
                        ))
                    # If current split is too large, recurse with smaller delimiter
                    if len(split) > self.config.chunk_size:
                        self._recursive_chunk(
                            content=split,
                            delimiters=delimiters[1:],
                            chunks=chunks,
                            document_id=document_id,
                            version_id=version_id,
                            page_number=page_number,
                        )
                        current_chunk = ""
                    else:
                        current_chunk = split + delimiter if delimiter else split

            # Add remaining content
            if current_chunk:
                chunks.append(self._create_chunk(
                    content=current_chunk.rstrip(),
                    document_id=document_id,
                    version_id=version_id,
                    chunk_order=len(chunks),
                    page_number=page_number,
                ))
        else:
            # No more delimiters, force chunk by size
            for i in range(0, len(content), self.config.chunk_size):
                chunk_content = content[i:i + self.config.chunk_size]
                chunks.append(self._create_chunk(
                    content=chunk_content,
                    document_id=document_id,
                    version_id=version_id,
                    chunk_order=len(chunks),
                    page_number=page_number,
                ))

    def _create_chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
        chunk_order: int,
        page_number: Optional[int] = None,
    ) -> Chunk:
        """Create a chunk with metadata."""
        import uuid

        chunk_id = str(uuid.uuid4())
        checksum = hashlib.sha256(content.encode()).hexdigest()

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            parent_chunk_id=None,
            content=content,
            chunk_type="recursive",
            page_number=page_number,
            section=None,
            heading_path=[],
            chunk_order=chunk_order,
            character_offset=0,
            character_end=len(content),
            token_count=self._estimate_tokens(content),
            overlap_tokens=0,
            checksum_sha256=checksum,
            metadata={},
        )

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())


class HeadingAwareChunker(BaseChunker):
    """Heading-aware chunking that respects document structure."""

    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content using heading hierarchy."""
        chunks = []
        current_section = []
        current_heading = ""
        heading_path = []
        character_offset = 0

        lines = content.split('\n')
        for line in lines:
            heading_match = re.match(r'^(#{1,6})\s+(.+)$', line)

            if heading_match:
                # Save current section if it exists
                if current_section:
                    section_content = '\n'.join(current_section)
                    chunks.append(self._create_chunk(
                        content=section_content,
                        document_id=document_id,
                        version_id=version_id,
                        chunk_order=len(chunks),
                        character_offset=character_offset,
                        heading_path=heading_path.copy(),
                    ))
                    character_offset += len(section_content) + 1
                    current_section = []

                # Update heading
                heading_level = len(heading_match.group(1))
                current_heading = heading_match.group(2)
                heading_path = heading_path[:heading_level - 1]  # Reset to appropriate level
                heading_path.append(current_heading)
                current_section.append(line)
            else:
                current_section.append(line)

                # Check if current section exceeds chunk size
                section_content = '\n'.join(current_section)
                if len(section_content) >= self.config.chunk_size:
                    chunks.append(self._create_chunk(
                        content=section_content,
                        document_id=document_id,
                        version_id=version_id,
                        chunk_order=len(chunks),
                        character_offset=character_offset,
                        heading_path=heading_path.copy(),
                    ))
                    character_offset += len(section_content) + 1
                    current_section = []

        # Add remaining content
        if current_section:
            section_content = '\n'.join(current_section)
            chunks.append(self._create_chunk(
                content=section_content,
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                character_offset=character_offset,
                heading_path=heading_path.copy(),
            ))

        return chunks

    def _create_chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
        chunk_order: int,
        character_offset: int,
        heading_path: list[str],
    ) -> Chunk:
        """Create a chunk with metadata."""
        import uuid

        chunk_id = str(uuid.uuid4())
        checksum = hashlib.sha256(content.encode()).hexdigest()
        section = heading_path[-1] if heading_path else None

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            parent_chunk_id=None,
            content=content,
            chunk_type="heading",
            page_number=None,
            section=section,
            heading_path=heading_path.copy(),
            chunk_order=chunk_order,
            character_offset=character_offset,
            character_end=character_offset + len(content),
            token_count=self._estimate_tokens(content),
            overlap_tokens=0,
            checksum_sha256=checksum,
            metadata={},
        )

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())


class ParagraphAwareChunker(BaseChunker):
    """Paragraph-aware chunking that respects paragraph boundaries."""

    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content using paragraph boundaries."""
        chunks = []
        current_chunk = ""
        character_offset = 0

        paragraphs = content.split('\n\n')
        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue

            test_chunk = current_chunk + "\n\n" + paragraph if current_chunk else paragraph

            if len(test_chunk) <= self.config.chunk_size:
                current_chunk = test_chunk
            else:
                if current_chunk:
                    chunks.append(self._create_chunk(
                        content=current_chunk,
                        document_id=document_id,
                        version_id=version_id,
                        chunk_order=len(chunks),
                        character_offset=character_offset,
                    ))
                    character_offset += len(current_chunk) + 2

                # If paragraph is too large, split it
                if len(paragraph) > self.config.chunk_size:
                    words = paragraph.split()
                    current_chunk = ""
                    for word in words:
                        test = current_chunk + " " + word if current_chunk else word
                        if len(test) <= self.config.chunk_size:
                            current_chunk = test
                        else:
                            if current_chunk:
                                chunks.append(self._create_chunk(
                                    content=current_chunk,
                                    document_id=document_id,
                                    version_id=version_id,
                                    chunk_order=len(chunks),
                                    character_offset=character_offset,
                                ))
                                character_offset += len(current_chunk) + 1
                            current_chunk = word
                else:
                    current_chunk = paragraph

        # Add remaining content
        if current_chunk:
            chunks.append(self._create_chunk(
                content=current_chunk,
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                character_offset=character_offset,
            ))

        return chunks

    def _create_chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
        chunk_order: int,
        character_offset: int,
    ) -> Chunk:
        """Create a chunk with metadata."""
        import uuid

        chunk_id = str(uuid.uuid4())
        checksum = hashlib.sha256(content.encode()).hexdigest()

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            parent_chunk_id=None,
            content=content,
            chunk_type="paragraph",
            page_number=None,
            section=None,
            heading_path=[],
            chunk_order=chunk_order,
            character_offset=character_offset,
            character_end=character_offset + len(content),
            token_count=self._estimate_tokens(content),
            overlap_tokens=0,
            checksum_sha256=checksum,
            metadata={},
        )

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())


class CodeAwareChunker(BaseChunker):
    """Code-aware chunking that preserves code blocks and structure."""

    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content preserving code blocks."""
        chunks = []
        in_code_block = False
        current_chunk = ""
        current_code_block = ""
        character_offset = 0

        lines = content.split('\n')
        for line in lines:
            # Check for code block markers
            if line.strip().startswith('```'):
                if in_code_block:
                    # End of code block
                    chunks.append(self._create_chunk(
                        content=current_code_block.strip(),
                        document_id=document_id,
                        version_id=version_id,
                        chunk_order=len(chunks),
                        character_offset=character_offset,
                        is_code_block=True,
                    ))
                    character_offset += len(current_code_block) + 1
                    current_code_block = ""
                    in_code_block = False
                else:
                    # Save current non-code chunk if it exists
                    if current_chunk.strip():
                        chunks.append(self._create_chunk(
                            content=current_chunk.strip(),
                            document_id=document_id,
                            version_id=version_id,
                            chunk_order=len(chunks),
                            character_offset=character_offset,
                            is_code_block=False,
                        ))
                        character_offset += len(current_chunk) + 1
                        current_chunk = ""
                    in_code_block = True
            else:
                if in_code_block:
                    current_code_block += line + '\n'
                else:
                    current_chunk += line + '\n'

                    # Check if non-code chunk exceeds size
                    if len(current_chunk) >= self.config.chunk_size:
                        chunks.append(self._create_chunk(
                            content=current_chunk.strip(),
                            document_id=document_id,
                            version_id=version_id,
                            chunk_order=len(chunks),
                            character_offset=character_offset,
                            is_code_block=False,
                        ))
                        character_offset += len(current_chunk) + 1
                        current_chunk = ""

        # Add remaining content
        if in_code_block and current_code_block.strip():
            chunks.append(self._create_chunk(
                content=current_code_block.strip(),
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                character_offset=character_offset,
                is_code_block=True,
            ))
        elif current_chunk.strip():
            chunks.append(self._create_chunk(
                content=current_chunk.strip(),
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                character_offset=character_offset,
                is_code_block=False,
            ))

        return chunks

    def _create_chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
        chunk_order: int,
        character_offset: int,
        is_code_block: bool,
    ) -> Chunk:
        """Create a chunk with metadata."""
        import uuid

        chunk_id = str(uuid.uuid4())
        checksum = hashlib.sha256(content.encode()).hexdigest()

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            parent_chunk_id=None,
            content=content,
            chunk_type="code" if is_code_block else "recursive",
            page_number=None,
            section=None,
            heading_path=[],
            chunk_order=chunk_order,
            character_offset=character_offset,
            character_end=character_offset + len(content),
            token_count=self._estimate_tokens(content),
            overlap_tokens=0,
            checksum_sha256=checksum,
            metadata={"is_code_block": is_code_block},
        )

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())


class MarkdownAwareChunker(HeadingAwareChunker):
    """Markdown-aware chunking that respects Markdown syntax."""

    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content respecting Markdown structure."""
        # Pre-process markdown content
        content = self._preprocess_markdown(content)
        return super().chunk(content, document_id, version_id)

    def _preprocess_markdown(self, content: str) -> str:
        """Pre-process markdown content for better chunking."""
        # Normalize line endings
        content = content.replace('\r\n', '\n').replace('\r', '\n')

        # Ensure proper spacing around headers
        content = re.sub(r'\n([#]+)\s', r'\n\1 ', content)

        return content


class TableAwareChunker(BaseChunker):
    """Table-aware chunking that preserves table structure."""

    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content preserving table structure."""
        chunks = []
        in_table = False
        current_chunk = ""
        current_table = ""
        character_offset = 0

        lines = content.split('\n')
        i = 0
        while i < len(lines):
            line = lines[i]

            # Detect table start (Markdown table)
            if self._is_table_line(line):
                if not in_table:
                    # Save current non-table chunk if it exists
                    if current_chunk.strip():
                        chunks.append(self._create_chunk(
                            content=current_chunk.strip(),
                            document_id=document_id,
                            version_id=version_id,
                            chunk_order=len(chunks),
                            character_offset=character_offset,
                            is_table=False,
                        ))
                        character_offset += len(current_chunk) + 1
                        current_chunk = ""
                    in_table = True

                # Collect table lines
                current_table += line + '\n'
                i += 1
                while i < len(lines) and self._is_table_line(lines[i]):
                    current_table += lines[i] + '\n'
                    i += 1

                # Create table chunk
                chunks.append(self._create_chunk(
                    content=current_table.strip(),
                    document_id=document_id,
                    version_id=version_id,
                    chunk_order=len(chunks),
                    character_offset=character_offset,
                    is_table=True,
                ))
                character_offset += len(current_table) + 1
                current_table = ""
                in_table = False
            else:
                current_chunk += line + '\n'

                # Check if non-table chunk exceeds size
                if len(current_chunk) >= self.config.chunk_size:
                    chunks.append(self._create_chunk(
                        content=current_chunk.strip(),
                        document_id=document_id,
                        version_id=version_id,
                        chunk_order=len(chunks),
                        character_offset=character_offset,
                        is_table=False,
                    ))
                    character_offset += len(current_chunk) + 1
                    current_chunk = ""
                i += 1

        # Add remaining content
        if current_chunk.strip():
            chunks.append(self._create_chunk(
                content=current_chunk.strip(),
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                character_offset=character_offset,
                is_table=False,
            ))

        return chunks

    def _is_table_line(self, line: str) -> bool:
        """Check if line is part of a table."""
        line = line.strip()
        if not line:
            return False

        # Check for pipe characters (Markdown table)
        if '|' in line:
            return True

        return False

    def _create_chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
        chunk_order: int,
        character_offset: int,
        is_table: bool,
    ) -> Chunk:
        """Create a chunk with metadata."""
        import uuid

        chunk_id = str(uuid.uuid4())
        checksum = hashlib.sha256(content.encode()).hexdigest()

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            parent_chunk_id=None,
            content=content,
            chunk_type="table" if is_table else "recursive",
            page_number=None,
            section=None,
            heading_path=[],
            chunk_order=chunk_order,
            character_offset=character_offset,
            character_end=character_offset + len(content),
            token_count=self._estimate_tokens(content),
            overlap_tokens=0,
            checksum_sha256=checksum,
            metadata={"is_table": is_table},
        )

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())


class SlideAwareChunker(BaseChunker):
    """Slide-aware chunking for presentation documents."""

    def chunk(self, content: str, document_id: str, version_id: Optional[str] = None) -> list[Chunk]:
        """Chunk content by slides/pages."""
        chunks = []
        character_offset = 0

        # Split by slide/page markers
        # Assuming slides are separated by double newlines or page markers
        slide_markers = [
            '\n\n=== PAGE BREAK ===\n\n',
            '\n\n---\n\n',
            '\n\n\n\n',
        ]

        for marker in slide_markers:
            if marker in content:
                slides = content.split(marker)
                break
        else:
            # Fallback: split by double newlines
            slides = content.split('\n\n')

        for i, slide_content in enumerate(slides):
            slide_content = slide_content.strip()
            if not slide_content:
                continue

            chunks.append(self._create_chunk(
                content=slide_content,
                document_id=document_id,
                version_id=version_id,
                chunk_order=len(chunks),
                character_offset=character_offset,
                slide_number=i + 1,
            ))
            character_offset += len(slide_content) + 1

        return chunks

    def _create_chunk(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str],
        chunk_order: int,
        character_offset: int,
        slide_number: int,
    ) -> Chunk:
        """Create a chunk with metadata."""
        import uuid

        chunk_id = str(uuid.uuid4())
        checksum = hashlib.sha256(content.encode()).hexdigest()

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            parent_chunk_id=None,
            content=content,
            chunk_type="slide",
            page_number=slide_number,
            section=f"Slide {slide_number}",
            heading_path=[],
            chunk_order=chunk_order,
            character_offset=character_offset,
            character_end=character_offset + len(content),
            token_count=self._estimate_tokens(content),
            overlap_tokens=0,
            checksum_sha256=checksum,
            metadata={"slide_number": slide_number},
        )

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())


class ChunkerFactory:
    """Factory for creating chunkers based on configuration."""

    _chunkers: dict[str, type[BaseChunker]] = {
        "recursive": RecursiveChunker,
        "heading": HeadingAwareChunker,
        "paragraph": ParagraphAwareChunker,
        "code": CodeAwareChunker,
        "table": TableAwareChunker,
        "markdown": MarkdownAwareChunker,
        "slide": SlideAwareChunker,
    }

    @classmethod
    def create_chunker(cls, config: ChunkingConfig) -> BaseChunker:
        """Create a chunker based on configuration.

        Args:
            config: Chunking configuration

        Returns:
            Configured chunker instance
        """
        chunker_class = cls._chunkers.get(config.chunk_type, RecursiveChunker)
        return chunker_class(config)

    @classmethod
    def register_chunker(cls, chunk_type: str, chunker_class: type[BaseChunker]) -> None:
        """Register a custom chunker.

        Args:
            chunk_type: Chunk type identifier
            chunker_class: Chunker class
        """
        cls._chunkers[chunk_type] = chunker_class


class ChunkingEngine:
    """Main chunking engine that coordinates different chunking strategies."""

    def __init__(self, config: Optional[ChunkingConfig] = None):
        self.config = config or ChunkingConfig()
        self.logger = get_logger(__name__)

    async def chunk_document(
        self,
        content: str,
        document_id: str,
        version_id: Optional[str] = None,
        page_segments: Optional[list[PageSegment]] = None,
    ) -> list[Chunk]:
        """Chunk a document using the configured strategy.

        Args:
            content: Document content to chunk
            document_id: Document ID
            version_id: Optional version ID

        Returns:
            List of chunks

        Raises:
            ValueError: If chunking fails
        """
        try:
            self.logger.info(
                "chunking_started",
                document_id=document_id,
                chunk_type=self.config.chunk_type,
                content_length=len(content),
            )

            chunker = ChunkerFactory.create_chunker(self.config)
            chunks = chunker.chunk(content, document_id, version_id, page_segments=page_segments)

            # Apply overlap if configured
            if self.config.chunk_overlap > 0 and len(chunks) > 1:
                chunks = self._apply_overlap(chunks)

            self.logger.info(
                "chunking_completed",
                document_id=document_id,
                chunks_created=len(chunks),
            )

            return chunks

        except Exception as exc:
            self.logger.error(
                "chunking_failed",
                document_id=document_id,
                error=str(exc),
                exc_info=True,
            )
            raise ValueError(f"Chunking failed: {exc}") from exc

    def _apply_overlap(self, chunks: list[Chunk]) -> list[Chunk]:
        """Apply overlap between consecutive chunks.

        Args:
            chunks: List of chunks

        Returns:
            Chunks with overlap applied
        """
        overlapped_chunks = []

        for i, chunk in enumerate(chunks):
            if i > 0 and self.config.chunk_overlap > 0:
                # Get overlap text from previous chunk
                prev_chunk = chunks[i - 1]
                overlap_text = prev_chunk.content[-self.config.chunk_overlap:]

                # Prepend overlap text to current chunk
                overlapped_content = overlap_text + "\n...overlapping text...\n" + chunk.content

                # Create new chunk with overlap
                overlapped_chunk = Chunk(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    version_id=chunk.version_id,
                    parent_chunk_id=chunk.parent_chunk_id,
                    content=overlapped_content,
                    chunk_type=chunk.chunk_type,
                    page_number=chunk.page_number,
                    section=chunk.section,
                    heading_path=chunk.heading_path,
                    chunk_order=chunk.chunk_order,
                    character_offset=max(0, chunk.character_offset - self.config.chunk_overlap),
                    character_end=chunk.character_end,
                    token_count=chunk.token_count + self._estimate_tokens(overlap_text),
                    overlap_tokens=self._estimate_tokens(overlap_text),
                    checksum_sha256=chunk.checksum_sha256,
                    metadata={**chunk.metadata, "has_overlap": True},
                )
                overlapped_chunks.append(overlapped_chunk)
            else:
                overlapped_chunks.append(chunk)

        return overlapped_chunks

    def _estimate_tokens(self, content: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(content.split())