"""Génère le PDF de présentation à partir du fichier markdown (via xhtml2pdf)."""
import markdown
from xhtml2pdf import pisa

# Lecture du markdown
with open("PRESENTATION.md", "r", encoding="utf-8") as f:
    md_content = f.read()

# Remplacement des emojis non supportés par la police Helvetica
emoji_map = {
    "✅": "[OK]",
    "❌": "[NON]",
    "🩺": "[Cabinet]",
    "↓": " puis ",
    "→": " vers ",
    "🟢": "[Libre]",
    "🔵": "[Réservé]",
    "💬": "[Chat]",
    "👋": "[Bonjour]",
    "🔍": "[Recherche]",
    "📋": "[Document]",
    "🎯": "[Cible]",
    "⚠️": "[Attention]",
    "🚨": "[Urgence]",
    "📊": "[Graphique]",
    "📁": "[Dossier]",
    "🔒": "[Sécurisé]",
    "🔑": "[Clé]",
    "📝": "[Note]",
    "🎙️": "[Audio]",
    "👨‍⚕️": "[Médecin]",
    "👩‍⚕️": "[Médecin]",
    "👤": "[Utilisateur]",
    "🏥": "[Clinique]",
}
for emoji, replacement in emoji_map.items():
    md_content = md_content.replace(emoji, replacement)

# Conversion markdown -> HTML
html_body = markdown.markdown(md_content, extensions=["extra", "tables"])

# HTML complet avec CSS pour une belle mise en page
html_full = f"""
<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="utf-8">
    <title>Medi AI — Clinique Al Amal — Présentation</title>
    <style>
        @page {{
            size: A4;
            margin: 2cm 2cm 2cm 2cm;
            @bottom-center {{
                content: "Medi AI — Clinique Al Amal — page " counter(page) " sur " counter(pages);
                font-size: 8pt;
                color: #666;
            }}
        }}
        body {{
            font-family: 'Segoe UI', 'DejaVu Sans', sans-serif;
            font-size: 10.5pt;
            line-height: 1.5;
            color: #333;
        }}
        h1 {{
            color: #0b4f4a;
            border-bottom: 3px solid #e0a526;
            padding-bottom: 0.5rem;
            font-size: 22pt;
            margin-top: 1.5rem;
        }}
        h2 {{
            color: #0b4f4a;
            font-size: 15pt;
            margin-top: 1.5rem;
            border-left: 4px solid #0b4f4a;
            padding-left: 0.8rem;
        }}
        h3 {{
            color: #0b4f4a;
            font-size: 12pt;
        }}
        p {{
            margin: 0.5rem 0;
            text-align: justify;
        }}
        table {{
            border-collapse: collapse;
            width: 100%;
            margin: 0.8rem 0;
            font-size: 9.5pt;
        }}
        th, td {{
            border: 1px solid #ccc;
            padding: 0.5rem;
            text-align: left;
        }}
        th {{
            background-color: #0b4f4a;
            color: white;
        }}
        tr:nth-child(even) {{
            background-color: #f2f7f6;
        }}
        code {{
            background-color: #f4f4f4;
            padding: 0.2rem 0.4rem;
            border-radius: 3px;
            font-family: 'Consolas', 'Courier New', monospace;
            font-size: 9pt;
        }}
        pre {{
            background-color: #f4f4f4;
            padding: 0.8rem;
            border-radius: 5px;
            overflow-x: auto;
        }}
        ul, ol {{
            margin: 0.5rem 0 0.5rem 1.5rem;
        }}
        li {{
            margin: 0.3rem 0;
            text-align: justify;
        }}
        .summary-box {{
            background-color: #e8f4f3;
            border: 1px solid #0b4f4a;
            border-radius: 6px;
            padding: 1rem;
            margin: 1rem 0;
        }}
        .footer-note {{
            font-size: 8.5pt;
            color: #666;
            font-style: italic;
            margin-top: 2rem;
            border-top: 1px solid #ccc;
            padding-top: 0.5rem;
        }}
    </style>
</head>
<body>
{html_body}
<div class="footer-note">
Projet étudiant — Module IA générative — Données fictives uniquement — Clinique Al Amal
</div>
</body>
</html>
"""

# Génération du PDF
with open("Medi_AI_Presentation.pdf", "wb") as pdf_file:
    pisa_status = pisa.CreatePDF(html_full, dest=pdf_file)

if pisa_status.err:
    print("Erreur lors de la génération du PDF")
else:
    print("PDF généré : Medi_AI_Presentation.pdf")