from django.db import migrations, models


SOCIETES = (
    ("CIAT", "CIAT", "CIAT"),
    ("BECTRANS SHIPPING AND LOGISTICS", "CBSL", "CBSL"),
    ("ABOU MERHI TOGO", "ABOU", "CAMT"),
    ("ADEFA SHIPPING", "ADSH", "CADE"),
    ("AQUA MARINE", "AQUA", "CAQM"),
    ("ATLANTIC SHIPPING TOGO", "ASH", "CAST"),
    ("AFRICA GLOBAL LOGISTICS TOGO", "ALT", "CSDV"),
    ("BRIGHTNESS MARITIME AGENCY", "BMA", "CBRI"),
    ("CIMENT DU TOGO", "CIM", "CITAL"),
    ("CMA CGM TOGO", "CMCT", "CDEL"),
    ("COTOTRAC", "COTO", "CCOT"),
    ("COTRACO", "CTRA", "CTRA"),
    ("CTR SARL", "CTR", "CCTR"),
    ("DADDO MARITIME", "DAD", "CDAD"),
    ("DELMAS TOGO P/C CMA CGM SA", "DLTC", "CDEL"),
    ("DIAMOND SHIPPING SERVICE Sarl", "DSS", "CDSS"),
    ("FORTIA CEMENT S.A", "FORT", "CTAL/OMA"),
    ("GATO SHIPPING", "GAT", "CGAT"),
    ("GLOBAL SHIPPING TOGO", "GLOS", "CGSH"),
    ("GMT SHIPPING TOGO SA", "GMT", "CGMT"),
    ("GRIMALDI TOGO", "GRIT", "CGAL"),
    ("HIPPOCAMPE INTERNATIONAL", "HCI", "CHIP"),
    ("HOPE AGENCE", "HOPE", "CHAS"),
    ("INNO TRANS TOGO", "ITT", "CITT"),
    ("SAAM (Societe Africaine d'Affretement Maritime)", "IMAR", "CMAR"),
    ("INTER SEAS TOGO", "IST", "CIST"),
    ("MAERSK-TOGO", "MLT", "CMAE"),
    ("MEDITERRANEAN SHIPPING COMPANY TOGO S.A.", "MSCT", "CMSC"),
    ("MEDLOG", "MED", "CMED"),
    ("MITRACO-TOGO", "MIT", "CMIT"),
    ("Multiservice Consig Transp et Transit", "MCTT", "CMTT"),
    ("NAVITRANS AFRICA-TOGO SARL", "NAT", "CNVT"),
    ("OIL AND MARINE AGENCIES", "OMA", "COMA"),
    ("PIL TOGO", "PILT", "CPIL"),
    ("PLURAL INTERNATIONAL ENTREPRISE", "PIE", "CPIE"),
    ("R-LOGISTIC TOGO", "RLOG", "CGET"),
    ("SAFMARINE CONT. LINE TOGO", "SCLT", "CSTCL"),
    ("SAGA-TOGO", "SAG", "CSAG"),
    ("SAWADOGO WAMANEGA", "SAWA", "CSAWA"),
    ("SCANTOGO MINES SA", "SCA", "SCA"),
    ("SGMT", "SGM", "SGM"),
    ("SHIPPING LOGISTICS AND TRADE ALLIANCE", "CSLT", "CSLT"),
    ("SOCIETE GENERALE DES MINES", "SGMI", "SGMI"),
    ("SOMAC", "SOM", "CSOM"),
    ("STAR MARINE AGENCY", "SMA", "SMA"),
    ("STCM", "STM", "CSTC"),
    ("TAAL", "TAL", "CTAL"),
    ("TOGO MARITIME", "TGM", "CGTM"),
    ("UMAT", "UMA", "CUMA"),
    ("UNITED WONDER MARINE SARL", "CUWM", "CUWM"),
    ("COMPAGNIE D'AGENCE MARITIME ET D'AFFRETEMENT", "CMAA", "CMAA"),
    ("HAWA", "HAWA", "HAWA"),
    ("SOKA SHIPPING LOGISTICS", "CSSL", "CSSL"),
    ("PAKO AGENCY LTD", "PAKO", "PAKO"),
    ("WEST ATLANTIC PORT SCE LTD", "CWAPS", "CWAPS"),
    ("CONCO GERAMAR", "CNGMA", "CNGMA"),
    ("SOCIETE DE PRODUITS ALIMENTAIRES (SOPAL)", "SOPA", "SOPA"),
    ("PORTSIDE-TOGO", "CPOR", "CPOR"),
    ("GOLD SHIPPING", "CGSH", "CGSH"),
    ("SAAM", "SAAM", "SAAM"),
    ("SITTMAN", "SITM", "SITM"),
    ("GROUPE SOMATRANS INTERNATIONAL", "UGSI", "UGSI"),
    ("WACEM Sarl", "WACEM", "WACEM"),
    ("AGL TOGO P/C COSCO", "CSDVCO", "CSDVCO"),
    ("AGL TOGO P/C OOCL", "CSDVOO", "CSDVOO"),
    ("SEA  LINK", "CSEA", "CSEA"),
    ("DIAMOND CEMENT TOGO", "WACT", "WACT"),
    ("DIAMOND CEMENT GHANA", "WACG", "WACG"),
    ("CBCT  TOGO", "CBCT", "CBCT"),
    ("SUPERMARITIME", "CSUP", "CSUP"),
    ("LOME SHIPPING", "CLSA", "CLSA"),
    ("RECA TOGO SAR", "CREC", "CREC"),
    ("SHIPPING SERVICES AND LOGISTICS", "C2SL", "C2SL"),
    ("NEW MARITIME", "CNEW", "CNEW"),
    ("SEA-INVEST SHIPPING AGENCY TOGO", "CSIS", "CSIS"),
    ("SNIT", "CSNI", "CSNI"),
    ("AFRICA INTEGRATED SERVICES LOME", "CAIS", "CAIS"),
)


def ajouter_societes(apps, schema_editor):
    Operateur = apps.get_model("declarations", "Operateur")
    database = schema_editor.connection.alias
    for nom, code_consignataire, code_guce in SOCIETES:
        valeurs = {
            "code_consignataire": code_consignataire,
            "code_guce": code_guce,
            "statut": "connu",
        }
        operateur = Operateur.objects.using(database).filter(nom=nom).order_by("pk").first()
        if operateur:
            for champ, valeur in valeurs.items():
                setattr(operateur, champ, valeur)
            operateur.save(using=database, update_fields=tuple(valeurs))
        else:
            Operateur.objects.using(database).create(nom=nom, **valeurs)


class Migration(migrations.Migration):

    dependencies = [
        ("declarations", "0009_heartbeat_import_worker"),
    ]

    operations = [
        migrations.AddField(
            model_name="operateur",
            name="code_consignataire",
            field=models.CharField(blank=True, max_length=50, verbose_name="Code consignataire"),
        ),
        migrations.AddField(
            model_name="operateur",
            name="code_guce",
            field=models.CharField(blank=True, max_length=50, verbose_name="Code GUCE"),
        ),
        migrations.RunPython(ajouter_societes, migrations.RunPython.noop),
    ]
