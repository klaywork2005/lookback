"""Prepare genre tables, the course paper, slides and offline replication package."""
import csv
import gzip
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "final"
TITLE = "Movie communities by shared genres"
AUTHOR = "Klay Garcia Bautista"


def genre_summary(d):
    ratings, votes, cells = defaultdict(list), defaultdict(list), defaultdict(Counter)
    with gzip.open(OUT / "movies.csv.gz", "rt", encoding="utf-8") as f:
        for movie in csv.DictReader(f):
            for genre in movie["genres"].split(" | "):
                ratings[genre].append(float(movie["rating"]))
                votes[genre].append(int(movie["votes"]))
                cells[genre][int(movie["community"])] += 1
    rows = []
    for genre in d["genres"]:
        r = dict(genre=genre, movies=len(ratings[genre]), mean_rating=mean(ratings[genre]),
                 median_rating=median(ratings[genre]), median_votes=median(votes[genre]))
        for g in d["groups"]:
            count = cells[genre][g["id"]]
            assert count == g["genres"].get(genre, 0)
            r[f"C{g['id']}"] = count
        rows.append(r)
    assert sum(r["movies"] for r in rows) == d["incidences"]
    with (OUT/"genres.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return rows


def export_paper():
    """Convert the edited Word manuscript to PDF using a private LibreOffice session."""
    import shutil
    import subprocess
    from tempfile import TemporaryDirectory

    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office is None:
        windows_office = Path(r"C:\Program Files\LibreOffice\program\soffice.com")
        if windows_office.is_file():
            office = str(windows_office)
    if office is None:
        raise RuntimeError("Install LibreOffice or export research-paper.docx to PDF in Word.")
    with TemporaryDirectory() as folder:
        temporary = Path(folder)
        profile = (temporary / "profile").as_uri()
        subprocess.run([office, f"-env:UserInstallation={profile}", "--headless",
                        "--convert-to", "pdf", "--outdir", str(temporary),
                        str(OUT / "research-paper.docx")], check=True)
        shutil.copyfile(temporary / "research-paper.pdf", OUT / "research-paper.pdf")


def make_slides(d,genres):
    slides=Presentation()
    slides.slide_width=Inches(13.33)
    slides.slide_height=Inches(7.5)
    slides.core_properties.title=TITLE
    slides.core_properties.author=AUTHOR
    def box(slide,text,x,y,w,h,size,color="243D4B",bold=False):
        shape=slide.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h))
        tf=shape.text_frame
        tf.word_wrap=True
        tf.text=text
        for paragraph in tf.paragraphs:
            paragraph.font.name="Aptos"
            paragraph.font.size=Pt(size)
            paragraph.font.bold=bold
            paragraph.font.color.rgb=RGBColor.from_string(color)
        return shape
    def add(kicker,title,points=(),image=None):
        slide=slides.slides.add_slide(slides.slide_layouts[6])
        box(slide,kicker.upper(),.6,.25,12,.4,15,"246D70",True)
        box(slide,title,.6,.75,12.2,.85,31,bold=True)
        if image:
            path=OUT/image
            with Image.open(path) as im: w,h=im.size
            area_width, area_height = (7.5,4.85) if points else (12.1,5.5)
            scale=min(area_width/w,area_height/h)
            slide.shapes.add_picture(str(path), Inches(.55+(area_width-w*scale)/2), Inches(1.48+(area_height-h*scale)/2),
                                     Inches(w*scale),Inches(h*scale))
            x,tw=8.32,4.27
        else:
            x,tw=.76,11.4
        step=min(1.5,4.8/max(1,len(points)))
        for j,point in enumerate(points):
            box(slide,point,x,1.75+j*step,tw,step-.03,18 if image else 23)
        box(slide,"CSCI 4150  Â·  "+AUTHOR,.62,7.0,9,.3,11,"607380")
        box(slide,str(len(slides.slides)),12.28,7.0,.7,.3,11,"607380")
        return slide
    add("Research question",TITLE,["What groups emerge when links depend only on shared genres?",
        "How do TMDB audience ratings differ after those groups are found?",
        "170,800 movies  /  19 genres  /  November 2026"])
    add("Data","Every eligible movie enters the final analysis",[
        "8,612 records from the original Azure catalog and 162,188 additions from TMDB.",
        "One row per TMDB ID, at least five votes, a valid rating, and one or more genre tags.",
        "Median audience participation is 14 votes per movie. Popularity has no role in final selection."])
    add("Movie network","Shared genres define a weighted edge",[
        "Each circle represents a real movie. A line joins two movies with overlapping genres.",
        "Inception and Interstellar share two of four distinct genres. Their edge weight is 0.50.",
        "The drawing shows the three most-voted films per community and every edge among them."],"movie-nodes.png")
    add("Computation","3,014 genre combinations represent all movies",[
        "A combination represents all movies carrying exactly the same set of genre labels.",
        "Within- and cross-combination weights account for every represented movie pair.",
        "The drawing shows all combinations. A spanning tree selects the display edges."],"genre-combinations.png")
    add("Structure","More than five billion movie connections",[
        f"{d['edges']:,} connected pairs, or {d['density']:.2%} of all possible pairs.",
        "The full graph has one connected component and zero movie cut vertices.",
        f"{d['degree']['movie']} has {d['degree']['value']:,} neighbors. Its seven labels connect it to a broad range of films."])
    add("Community detection","All 19 genres contribute to four communities",[
        "Leiden finds groups from weighted movie connections. The number of groups is an output.",
        "At resolution 1 the groups contain 58,248, 52,623, 40,614 and 19,315 films. Modularity is 0.3963.",
        "The Social Dilemma belongs to one community and contributes to both Drama and Documentary."],"genre-composition.png")
    add("Genres","All 19 genres and their community memberships",image="genre-table-leiden.png")
    add("Audience ratings","Community means range from 5.54 to 6.55",[
        "Drama-led C1 averages 5.98 and comedy-led C2 averages 5.88.",
        "Thriller/horror-led C3 averages 5.54 and documentary-led C4 averages 6.55.",
        "The spreads overlap. Genre community alone is a weak guide to one particular film."],"ratings.png")
    add("Sensitivity","Raising the vote floor changes the sample",[
        "Memberships are fixed. Each threshold includes only movies with enough votes.",
        "At 1,000 votes the mean rises in every community. Only 25 films remain in C4.",
        "This comparison reflects a change in which films qualify."],"vote-sensitivity.png")
    add("Centrality","Degree, strength and betweenness answer different questions",[
        "Degree counts neighbors. Strength gives closer genre matches more weight.",
        "The Truman Show shares the highest strength with 6,581 other films.",
        "Hackers Wanted ranks first in estimated betweenness from 192 sampled movie sources. Its precise rank is uncertain."])
    add("Robustness","The full-catalog partition is stable across three seeds",[
        "Seeds 42, 7 and 2026 gave identical Leiden assignments at resolution 1.",
        f"Louvain agreement with Leiden was {d['runs'][-1]['ari']:.3f} on the adjusted Rand index.",
        "The two algorithms found similar groups, with some differences at community boundaries."])
    add("Conclusions","Genre overlap organizes the catalog at two levels",[
        "Four broad communities summarize connectivity. All 19 original labels remain available for comparison.",
        "Ratings describe TMDB audiences. Differences in who rates which movies limit causal interpretation.",
        "Sources: TMDB, NetworkX, Traag et al. (2019), Blondel et al. (2008), Brandes (2001). Data and code accompany the paper."])
    slides.save(OUT/"presentation.pptx")


def package():
    files=["final/research-paper.docx","data/movies.sqlite3","requirements.txt","schema.sql",
           "import_movies.py","final_analysis.py","study_checks.py","final/study-checks.json","final/genre-community-ratings.csv","final/study-design.png","final/resolution-sweep.png","final_figures.py","figure_style.py","genre_figures.py","final_report.py","README.md","LICENSE"]
    with zipfile.ZipFile(OUT/"replication.zip","w",compression=zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(ROOT/f,arcname=f)


def build_report():
    from final_figures import genre_table_figure
    results=json.loads((OUT/"results.json").read_text(encoding="utf-8"))
    rows=genre_summary(results)
    genre_table_figure(rows,results["groups"],OUT)
    export_paper()
    make_slides(results,rows)
    package()
    print(f"Wrote {len(rows)} genre rows, the formatted research paper, and 12 slides.")


if __name__=="__main__":
    build_report()

