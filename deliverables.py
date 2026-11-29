"""Build the final deliverables after final_analysis.py has run.

    python deliverables.py

1. final/research-paper.pdf   exported from final/research-paper.docx (needs LibreOffice)
2. final/replication.zip      data snapshot + code, so the analysis can be rerun offline

The paper itself is written by hand in research-paper.docx; this script only
converts it to PDF.
"""

import shutil
import subprocess
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "final"


def export_pdf():
    """Convert the Word paper to PDF with LibreOffice (or do File > Export in Word)."""
    office = shutil.which("soffice") or shutil.which("libreoffice")
    windows_path = Path(r"C:\Program Files\LibreOffice\program\soffice.com")
    if office is None and windows_path.is_file():
        office = str(windows_path)
    if office is None:
        print("LibreOffice not found; export research-paper.docx to PDF from Word instead.")
        return
    with TemporaryDirectory() as tmp:
        # A throwaway profile keeps this from clashing with an open LibreOffice window.
        profile = (Path(tmp) / "profile").as_uri()
        subprocess.run([office, f"-env:UserInstallation={profile}", "--headless",
                        "--convert-to", "pdf", "--outdir", tmp,
                        str(OUT / "research-paper.docx")], check=True)
        shutil.copyfile(Path(tmp) / "research-paper.pdf", OUT / "research-paper.pdf")


def make_replication_zip():
    """Bundle the data snapshot and code so anyone can rerun the analysis offline."""
    files = ["README.md", "LICENSE", "requirements.txt", "schema.sql", "import_movies.py",
             "final_analysis.py", "figures.py", "deliverables.py", "data/movies.sqlite3",
             "final/research-paper.docx"]
    with zipfile.ZipFile(OUT / "replication.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in files:
            z.write(ROOT / name, arcname=name)


def main():
    export_pdf()
    make_replication_zip()
    print("Wrote research-paper.pdf and replication.zip.")


if __name__ == "__main__":
    main()
