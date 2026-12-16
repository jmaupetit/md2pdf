"""md2pdf tests for the core module."""

import pytest
from jinja2.exceptions import SecurityError
from markdown import markdown
from pypdf import PdfReader

from md2pdf import md2pdf
from md2pdf.conf import MARKDOWN_BASE_EXTENSIONS
from md2pdf.exceptions import ValidationError

from .defaults import INPUT_MD, OUTPUT_PDF


def test_generate_pdf_from_markdown_file():
    """Generate a PDF from markdown file content."""
    assert not OUTPUT_PDF.exists()

    md2pdf(pdf=OUTPUT_PDF, md=INPUT_MD)
    assert OUTPUT_PDF.exists()


def test_generate_pdf_from_raw_markdown():
    """Generate a PDF from raw markdown content."""
    assert not OUTPUT_PDF.exists()

    md2pdf(OUTPUT_PDF, raw="# hi there!")
    assert OUTPUT_PDF.exists()

    # Content
    reader = PdfReader(OUTPUT_PDF)
    assert reader.pages[0].extract_text() == "hi there!"


def test_generate_pdf_with_jinja_frontmatter_input():
    """Generate a PDF using a frontmatter header source and a Jinja template."""
    assert not OUTPUT_PDF.exists()

    raw = "\n".join(
        [
            "---",
            "name: John",
            "id: 2",
            "---",
            "Hey {{ name }} 👋\n",
            "ID: {{ id }}",
        ]
    )
    md2pdf(OUTPUT_PDF, raw=raw, render_template=True)
    assert OUTPUT_PDF.exists()

    # Content
    reader = PdfReader(OUTPUT_PDF)
    assert reader.pages[0].extract_text() == "Hey John 👋\nID: 2"


def test_generate_pdf_with_jinja_context_input():
    """Generate a PDF using an input context and Jinja template."""
    assert not OUTPUT_PDF.exists()

    raw = "\n".join(
        [
            "Hey {{ name }} 👋\n",
            "ID: {{ id }}",
        ]
    )
    md2pdf(OUTPUT_PDF, raw=raw, context={"name": "John", "id": 2}, render_template=True)
    assert OUTPUT_PDF.exists()

    # Content
    reader = PdfReader(OUTPUT_PDF)
    assert reader.pages[0].extract_text() == "Hey John 👋\nID: 2"


def test_generate_pdf_with_jinja_frontmatter_and_context_input():
    """Generate a PDF using a frontmatter header source, a context and a template.

    Frontmatter value takes precedence over direct context.
    """
    assert not OUTPUT_PDF.exists()

    raw = "\n".join(
        [
            "---",
            "name: Jane",
            "id: 2",
            "---",
            "Hey {{ name }} 👋\n",
            "ID: {{ id }}",
        ]
    )
    md2pdf(OUTPUT_PDF, raw=raw, context={"name": "John"}, render_template=True)
    assert OUTPUT_PDF.exists()

    # Content
    reader = PdfReader(OUTPUT_PDF)
    assert reader.pages[0].extract_text() == "Hey Jane 👋\nID: 2"


def test_generate_pdf_without_template_renders_jinja_tags_literally():
    """Generate a PDF without template rendering: Jinja tags are not interpreted."""
    assert not OUTPUT_PDF.exists()

    raw = "Hey {{ name }}"
    md2pdf(OUTPUT_PDF, raw=raw, context={"name": "John"})
    assert OUTPUT_PDF.exists()

    # Content
    reader = PdfReader(OUTPUT_PDF)
    assert reader.pages[0].extract_text() == "Hey {{ name }}"


def test_generate_pdf_with_template_renders_jinja_loops():
    """Generate a PDF with template rendering: Jinja loops keep working."""
    assert not OUTPUT_PDF.exists()

    raw = "\n".join(
        [
            "---",
            "groceries:",
            "  - apple",
            "  - orange",
            "---",
            "Result: {% for item in groceries %}{{ item }}, {% endfor %}",
        ]
    )
    md2pdf(OUTPUT_PDF, raw=raw, render_template=True)
    assert OUTPUT_PDF.exists()

    # Content
    reader = PdfReader(OUTPUT_PDF)
    assert reader.pages[0].extract_text() == "Result: apple, orange, "


def test_generate_pdf_with_template_blocks_unsafe_attribute_access():
    """Generate a PDF with template rendering: unsafe attribute access is blocked.

    The sandbox should prevent template expressions from reaching Python
    internals (server-side template injection).
    """
    assert not OUTPUT_PDF.exists()

    raw = "{{ cycler.__init__.__globals__.os }}"
    with pytest.raises(SecurityError):
        md2pdf(OUTPUT_PDF, raw=raw, render_template=True)
    assert not OUTPUT_PDF.exists()


def test_raises_a_validation_error_when_generated_html_is_empty():
    """Raise a ValidationError when generated HTML is empty."""
    with pytest.raises(ValidationError):
        md2pdf(OUTPUT_PDF)


IMG = "![A cat](cat.png)"


def test_standalone_image_is_not_captioned_by_default():
    """Default behavior leaves a standalone image uncaptioned."""
    html = markdown(IMG, extensions=MARKDOWN_BASE_EXTENSIONS)
    assert "<figure>" not in html
    assert "<figcaption>" not in html
    assert '<p><img alt="A cat" src="cat.png" /></p>' in html


def test_standalone_image_is_captioned_with_its_alt_text():
    """A standalone image becomes a figure captioned with its alt text."""
    html = markdown(IMG, extensions=MARKDOWN_BASE_EXTENSIONS + ["figure_captions"])
    assert "<figure>" in html
    assert '<img alt="A cat" src="cat.png" />' in html
    assert "<figcaption>A cat</figcaption>" in html
    assert "<p>" not in html


def test_inline_image_stays_inline():
    """An image inside a sentence is not turned into a figure."""
    raw = "Look at this ![A cat](cat.png) right here."
    html = markdown(raw, extensions=MARKDOWN_BASE_EXTENSIONS + ["figure_captions"])
    assert "<figure>" not in html
    assert "<figcaption>" not in html
    assert html.startswith("<p>Look at this <img")


def test_generate_pdf_with_figure_captions_extra():
    """Generate a PDF with captioned standalone images using extras."""
    assert not OUTPUT_PDF.exists()

    md2pdf(
        OUTPUT_PDF,
        raw="# Title\n\n![A lovely caption](missing.png)\n",
        extras=["figure_captions"],
    )
    assert OUTPUT_PDF.exists()

    reader = PdfReader(OUTPUT_PDF)
    assert "A lovely caption" in reader.pages[0].extract_text()


def test_figure_captions_extension_is_importable_by_module_path():
    """The extension can also be enabled using its module path."""
    html = markdown(IMG, extensions=["md2pdf.figure_captions"])
    assert "<figcaption>A cat</figcaption>" in html
