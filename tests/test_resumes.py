"""Resume uploads stay local and reject unsupported or oversized files."""
import io
import zipfile
import unittest

from pypdf import PdfWriter

from server.resumes import MAX_FILE_BYTES, extract_resume


class ResumeParserTest(unittest.TestCase):
    def test_utf8_and_cp1251_text(self):
        text = "Разработчик Python с опытом тестирования"
        self.assertEqual(extract_resume("resume.txt", text.encode("utf-8")), text)
        self.assertEqual(extract_resume("resume.txt", text.encode("cp1251")), text)

    def test_docx_text_extraction(self):
        document = b'''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:body><w:p><w:r><w:t>Python developer</w:t></w:r></w:p>
            <w:p><w:r><w:t>FastAPI and SQL</w:t></w:r></w:p></w:body></w:document>'''
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("word/document.xml", document)
        self.assertEqual(extract_resume("resume.docx", output.getvalue()), "Python developer\nFastAPI and SQL")

    def test_empty_pdf_and_size_limit(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        output = io.BytesIO()
        writer.write(output)
        with self.assertRaisesRegex(ValueError, "не найден текст"):
            extract_resume("resume.pdf", output.getvalue())
        with self.assertRaisesRegex(ValueError, "5 МБ"):
            extract_resume("resume.txt", b"a" * (MAX_FILE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "Поддерживаются"):
            extract_resume("resume.exe", b"hello world")


if __name__ == "__main__":
    unittest.main()
