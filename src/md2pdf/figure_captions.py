"""Markdown extension captioning standalone images with their alt text.

Enable it with the `figure_captions` name, e.g. `md2pdf --extras figure_captions`.
"""

from xml.etree.ElementTree import Element, SubElement

from markdown import Markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor


class FigureCaptionTreeprocessor(Treeprocessor):
    """Wrap paragraphs containing only an image in a captioned figure."""

    def run(self, root: Element) -> None:
        """Turn standalone image paragraphs into figures, recursively."""
        for parent in root.iter():
            for child in parent:
                if self._is_standalone_image(child):
                    self._to_figure(child)

    @staticmethod
    def _is_standalone_image(element: Element) -> bool:
        """Check that a paragraph holds one captionable image and nothing else."""
        if element.tag != "p" or len(element) != 1:
            return False
        image = element[0]
        return (
            image.tag == "img"
            and not (element.text or "").strip()
            and not (image.tail or "").strip()
            and bool((image.get("alt") or "").strip())
        )

    @staticmethod
    def _to_figure(paragraph: Element) -> None:
        """Convert the paragraph in place and add its caption."""
        image = paragraph[0]
        image.tail = None
        paragraph.tag = "figure"
        caption = SubElement(paragraph, "figcaption")
        caption.text = (image.get("alt") or "").strip()


class FigureCaptionExtension(Extension):
    """Caption standalone images with their alt text."""

    def extendMarkdown(self, md: Markdown) -> None:
        """Register the tree processor (after inline processing)."""
        md.treeprocessors.register(
            FigureCaptionTreeprocessor(md), "md2pdf_figure_captions", 10
        )


def makeExtension(**kwargs) -> FigureCaptionExtension:
    """Create the extension (Python-Markdown entry point)."""
    return FigureCaptionExtension(**kwargs)
