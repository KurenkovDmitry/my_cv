"""Безопасное извлечение текста из DOCX и ODT средствами стандартной библиотеки."""

from __future__ import annotations

import xml.etree.ElementTree as ElementTree
from io import BytesIO
from zipfile import BadZipFile, ZipFile, ZipInfo

from portfolio_cv_importer.errors import InvalidOfficeDocumentError

_DOCX_DOCUMENT_MEMBER = "word/document.xml"
_ODT_CONTENT_MEMBER = "content.xml"
_ODT_MIMETYPE_MEMBER = "mimetype"
_ODT_TEXT_MIMETYPE = b"application/vnd.oasis.opendocument.text"
_MAX_XML_MEMBER_BYTES = 16 * 1024 * 1024
_MAX_COMPRESSION_RATIO = 200
_FORBIDDEN_XML_MARKERS = (b"<!DOCTYPE", b"<!ENTITY")


def extract_lines_from_docx(source_bytes: bytes) -> list[str]:
    """Извлекает абзацы WordprocessingML из DOCX без выполнения макросов.

    Читается только фиксированный `word/document.xml`. Размер распакованного XML
    и коэффициент сжатия ограничены, поэтому произвольные archive paths, вложения,
    макросы и потенциальные ZIP-bomb entries не обрабатываются.
    """

    try:
        with ZipFile(BytesIO(source_bytes)) as archive:
            xml_bytes = _read_safe_archive_member(archive, _DOCX_DOCUMENT_MEMBER)
        document_root = _parse_safe_xml(xml_bytes)
        return _collect_paragraph_lines(document_root, paragraph_tags={"p"})
    except (BadZipFile, KeyError, ElementTree.ParseError, ValueError) as error:
        raise InvalidOfficeDocumentError("docx") from error


def extract_lines_from_odt(source_bytes: bytes) -> list[str]:
    """Извлекает абзацы OpenDocument Text из ODT без сторонних библиотек.

    Перед XML-разбором проверяется стандартный MIME member. Embedded objects,
    скрипты и внешние ссылки не читаются, а XML с DTD/entity отклоняется.
    """

    try:
        with ZipFile(BytesIO(source_bytes)) as archive:
            mimetype_bytes = _read_safe_archive_member(archive, _ODT_MIMETYPE_MEMBER)
            if mimetype_bytes.strip() != _ODT_TEXT_MIMETYPE:
                raise ValueError("ODT archive contains an unexpected MIME type.")
            xml_bytes = _read_safe_archive_member(archive, _ODT_CONTENT_MEMBER)
        document_root = _parse_safe_xml(xml_bytes)
        return _collect_paragraph_lines(document_root, paragraph_tags={"h", "p"})
    except (BadZipFile, KeyError, ElementTree.ParseError, ValueError) as error:
        raise InvalidOfficeDocumentError("odt") from error


def _read_safe_archive_member(archive: ZipFile, member_name: str) -> bytes:
    """Читает один известный member после проверок размера и сжатия."""

    member_info = archive.getinfo(member_name)
    _validate_archive_member(member_info)
    member_bytes = archive.read(member_info)
    if len(member_bytes) != member_info.file_size:
        raise ValueError("Office archive member size does not match its metadata.")
    return member_bytes


def _validate_archive_member(member_info: ZipInfo) -> None:
    """Отклоняет зашифрованные, слишком большие и аномально сжатые entries."""

    if member_info.flag_bits & 0x1:
        raise ValueError("Encrypted office archive members are not supported.")
    if member_info.file_size > _MAX_XML_MEMBER_BYTES:
        raise ValueError("Office archive member exceeds the extraction limit.")
    compressed_size = max(member_info.compress_size, 1)
    if member_info.file_size / compressed_size > _MAX_COMPRESSION_RATIO:
        raise ValueError("Office archive member compression ratio exceeds the safety limit.")


def _parse_safe_xml(xml_bytes: bytes) -> ElementTree.Element:
    """Разбирает XML после явного запрета DTD и пользовательских entity."""

    upper_xml = xml_bytes.upper()
    if any(marker in upper_xml for marker in _FORBIDDEN_XML_MARKERS):
        raise ValueError("Office XML contains a forbidden DTD or entity declaration.")
    return ElementTree.fromstring(xml_bytes)


def _collect_paragraph_lines(
    document_root: ElementTree.Element,
    *,
    paragraph_tags: set[str],
) -> list[str]:
    """Преобразует XML-параграфы в строки, сохраняя tabs и переносы."""

    extracted_lines: list[str] = []
    for xml_element in document_root.iter():
        if _local_name(xml_element.tag) not in paragraph_tags:
            continue
        paragraph_text = _collect_element_text(xml_element).strip()
        extracted_lines.extend(line.strip() for line in paragraph_text.splitlines() if line.strip())
    return extracted_lines


def _collect_element_text(xml_element: ElementTree.Element) -> str:
    """Рекурсивно собирает видимый текст DOCX/ODT-узла."""

    text_parts: list[str] = []
    if xml_element.text:
        text_parts.append(xml_element.text)
    for child_element in xml_element:
        child_local_name = _local_name(child_element.tag)
        if child_local_name == "tab":
            text_parts.append("\t")
        elif child_local_name in {"br", "line-break"}:
            text_parts.append("\n")
        elif child_local_name == "s":
            text_parts.append(" " * _read_repeated_space_count(child_element))
        else:
            text_parts.append(_collect_element_text(child_element))
        if child_element.tail:
            text_parts.append(child_element.tail)
    return "".join(text_parts)


def _read_repeated_space_count(xml_element: ElementTree.Element) -> int:
    """Читает `text:c` ODT и ограничивает число повторяемых пробелов."""

    for attribute_name, attribute_value in xml_element.attrib.items():
        if _local_name(attribute_name) != "c":
            continue
        try:
            return min(max(int(attribute_value), 1), 100)
        except ValueError:
            return 1
    return 1


def _local_name(qualified_name: str) -> str:
    """Удаляет XML namespace из имени элемента или атрибута."""

    return qualified_name.rsplit("}", 1)[-1]
