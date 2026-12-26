"""Safe official college/university syllabus lookup for Nexbodh (v2).

Covers major Telangana, Andhra Pradesh, and national Indian engineering
universities & famous autonomous colleges, plus student-contributed college
entries stored in SQLite & Firestore (`nexbodh_colleges`) so the next student
from the same college sees it automatically.

Personal accounts, passwords, quiz scores, and progress stay 100% private.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from .syllabus_parser import parse_syllabus_pdf, parse_syllabus_text

MAX_FETCH_BYTES = 10 * 1024 * 1024  # 10 MB
FETCH_TIMEOUT_SECS = 8

# Curated directory: major Telangana, Andhra Pradesh & national universities/autonomous colleges
UNIVERSITY_PORTALS: List[Dict[str, Any]] = [
    # --- TELANGANA UNIVERSITIES & INSTITUTES ---
    {
        "id": "jntuh",
        "name": "Jawaharlal Nehru Technological University Hyderabad (JNTUH)",
        "short": "JNTUH",
        "aliases": ["jntuh", "jntu hyderabad", "jntu hyd", "jntuhuceh"],
        "portal_url": "https://jntuh.ac.in/syllabus",
        "home_url": "https://jntuh.ac.in",
        "regulations": ["R22", "R18", "R16"],
        "state": "Telangana",
    },
    {
        "id": "ou",
        "name": "Osmania University (OU), Hyderabad",
        "short": "OU",
        "aliases": ["osmania", "osmania university", "uceou"],
        "portal_url": "https://www.osmania.ac.in/syllabus.php",
        "home_url": "https://www.osmania.ac.in",
        "regulations": ["CBCS", "AICTE"],
        "state": "Telangana",
    },
    {
        "id": "ku",
        "name": "Kakatiya University (KU), Warangal",
        "short": "KU",
        "aliases": ["kakatiya", "kakatiya university", "kucet"],
        "portal_url": "https://kakatiya.ac.in/",
        "home_url": "https://kakatiya.ac.in/",
        "regulations": ["CBCS", "R22"],
        "state": "Telangana",
    },
    {
        "id": "nitw",
        "name": "National Institute of Technology Warangal (NITW)",
        "short": "NIT Warangal",
        "aliases": ["nitw", "nit warangal", "national institute of technology warangal"],
        "portal_url": "https://www.nitw.ac.in/",
        "home_url": "https://www.nitw.ac.in/",
        "regulations": ["B.Tech"],
        "state": "Telangana",
    },
    {
        "id": "iith",
        "name": "Indian Institute of Technology Hyderabad (IITH)",
        "short": "IIT Hyderabad",
        "aliases": ["iith", "iit hyderabad", "indian institute of technology hyderabad"],
        "portal_url": "https://www.iith.ac.in/",
        "home_url": "https://www.iith.ac.in/",
        "regulations": ["B.Tech"],
        "state": "Telangana",
    },
    {
        "id": "iiith",
        "name": "IIIT Hyderabad",
        "short": "IIIT-H",
        "aliases": ["iiith", "iiit hyderabad", "international institute of information technology hyderabad"],
        "portal_url": "https://www.iiit.ac.in/academics/",
        "home_url": "https://www.iiit.ac.in/",
        "regulations": ["B.Tech"],
        "state": "Telangana",
    },
    {
        "id": "rgukt_basar",
        "name": "RGUKT Basar (IIIT Basar)",
        "short": "RGUKT Basar",
        "aliases": ["rgukt basar", "iiit basar"],
        "portal_url": "https://www.rgukt.ac.in/",
        "home_url": "https://www.rgukt.ac.in/",
        "regulations": ["E1-E4"],
        "state": "Telangana",
    },
    {
        "id": "cbit",
        "name": "Chaitanya Bharathi Institute of Technology (CBIT), Hyderabad",
        "short": "CBIT",
        "aliases": ["cbit", "chaitanya bharathi"],
        "portal_url": "https://www.cbit.ac.in/",
        "home_url": "https://www.cbit.ac.in/",
        "regulations": ["R22", "R20", "R18"],
        "state": "Telangana",
    },
    {
        "id": "vnr",
        "name": "VNR Vignana Jyothi Institute of Engineering & Technology (VNR VJIET)",
        "short": "VNR VJIET",
        "aliases": ["vnr", "vnr vjiet", "vignana jyothi"],
        "portal_url": "https://vnrvjiet.ac.in/",
        "home_url": "https://vnrvjiet.ac.in/",
        "regulations": ["R22", "R19", "R18"],
        "state": "Telangana",
    },
    {
        "id": "vasavi",
        "name": "Vasavi College of Engineering, Hyderabad",
        "short": "Vasavi",
        "aliases": ["vasavi", "vce hyderabad", "vasavi college of engineering"],
        "portal_url": "https://www.vce.ac.in/",
        "home_url": "https://www.vce.ac.in/",
        "regulations": ["R22", "R20", "CBCS"],
        "state": "Telangana",
    },
    {
        "id": "griet",
        "name": "Gokaraju Rangaraju Institute of Engineering & Technology (GRIET)",
        "short": "GRIET",
        "aliases": ["griet", "gokaraju rangaraju", "gokaraju"],
        "portal_url": "https://www.griet.ac.in/",
        "home_url": "https://www.griet.ac.in/",
        "regulations": ["GR22", "GR20", "GR18"],
        "state": "Telangana",
    },
    {
        "id": "cvr",
        "name": "CVR College of Engineering, Hyderabad",
        "short": "CVR",
        "aliases": ["cvr", "cvr college"],
        "portal_url": "https://cvr.ac.in/",
        "home_url": "https://cvr.ac.in/",
        "regulations": ["R22", "R18"],
        "state": "Telangana",
    },
    {
        "id": "kmit",
        "name": "Keshav Memorial Institute of Technology (KMIT), Hyderabad",
        "short": "KMIT",
        "aliases": ["kmit", "keshav memorial"],
        "portal_url": "https://kmit.in/",
        "home_url": "https://kmit.in/",
        "regulations": ["KR23", "KR21", "R22"],
        "state": "Telangana",
    },
    {
        "id": "bvrit",
        "name": "BVRIT Narsapur / BVRIT Hyderabad",
        "short": "BVRIT",
        "aliases": ["bvrit", "bvr raju", "bvrith"],
        "portal_url": "https://bvrit.ac.in/",
        "home_url": "https://bvrit.ac.in/",
        "regulations": ["R22", "R20", "R18"],
        "state": "Telangana",
    },
    {
        "id": "snist",
        "name": "Sreenidhi Institute of Science and Technology (SNIST)",
        "short": "SNIST",
        "aliases": ["snist", "sreenidhi"],
        "portal_url": "https://sreenidhi.edu.in/",
        "home_url": "https://sreenidhi.edu.in/",
        "regulations": ["R22", "R18"],
        "state": "Telangana",
    },
    {
        "id": "mgit",
        "name": "Mahatma Gandhi Institute of Technology (MGIT), Hyderabad",
        "short": "MGIT",
        "aliases": ["mgit", "mahatma gandhi institute of technology"],
        "portal_url": "https://mgit.ac.in/",
        "home_url": "https://mgit.ac.in/",
        "regulations": ["MR22", "MR21", "R22"],
        "state": "Telangana",
    },
    {
        "id": "mlrit",
        "name": "MLR Institute of Technology (MLRIT), Hyderabad",
        "short": "MLRIT",
        "aliases": ["mlrit", "mlr institute", "marri laxmaredy"],
        "portal_url": "https://mlrinstitutions.ac.in/",
        "home_url": "https://mlrinstitutions.ac.in/",
        "regulations": ["MLR22", "MLR20", "R22"],
        "state": "Telangana",
    },
    {
        "id": "mvsr",
        "name": "MVSR Engineering College, Hyderabad",
        "short": "MVSR",
        "aliases": ["mvsr", "maturi venkata subba rao"],
        "portal_url": "https://www.mvsrec.edu.in/",
        "home_url": "https://www.mvsrec.edu.in/",
        "regulations": ["CBCS", "R22"],
        "state": "Telangana",
    },
    {
        "id": "vardhaman",
        "name": "Vardhaman College of Engineering, Hyderabad",
        "short": "Vardhaman",
        "aliases": ["vardhaman", "vce shamshabad"],
        "portal_url": "https://vardhaman.org/",
        "home_url": "https://vardhaman.org/",
        "regulations": ["VCE-R22", "VCE-R20"],
        "state": "Telangana",
    },
    {
        "id": "anurag",
        "name": "Anurag University, Hyderabad",
        "short": "Anurag Univ",
        "aliases": ["anurag", "anurag university", "cvsr"],
        "portal_url": "https://anurag.edu.in/",
        "home_url": "https://anurag.edu.in/",
        "regulations": ["R22", "R20"],
        "state": "Telangana",
    },
    {
        "id": "mru",
        "name": "Malla Reddy University / MREC / MRCET, Hyderabad",
        "short": "Malla Reddy",
        "aliases": ["malla reddy", "mru", "mrec", "mrcet", "mrce"],
        "portal_url": "https://www.mallareddyuniversity.ac.in/",
        "home_url": "https://www.mallareddyuniversity.ac.in/",
        "regulations": ["MR22", "R22", "R20"],
        "state": "Telangana",
    },
    {
        "id": "cmr",
        "name": "CMR College of Engineering & Technology / CMRIT, Hyderabad",
        "short": "CMR",
        "aliases": ["cmr", "cmrcet", "cmrit", "cmrec"],
        "portal_url": "https://cmrcet.ac.in/",
        "home_url": "https://cmrcet.ac.in/",
        "regulations": ["R22", "R18"],
        "state": "Telangana",
    },
    {
        "id": "crrao",
        "name": "C.R. Rao Advanced Institute of Mathematics, Statistics and Computer Science (CR Rao AIMSCS)",
        "short": "CR Rao AIMSCS",
        "aliases": ["cr rao", "crrao", "crraoaimscs", "c.r. rao", "aimscs"],
        "portal_url": "https://www.crraoaimscs.res.in/",
        "home_url": "https://www.crraoaimscs.res.in/",
        "regulations": ["R22", "R20", "R18"],
        "state": "Telangana",
    },
    {
        "id": "kitsw",
        "name": "Kakatiya Institute of Technology & Science (KITS Warangal)",
        "short": "KITS Warangal",
        "aliases": ["kitsw", "kits warangal"],
        "portal_url": "https://www.kitsw.ac.in/",
        "home_url": "https://www.kitsw.ac.in/",
        "regulations": ["URR18", "URR22"],
        "state": "Telangana",
    },
    {
        "id": "iare",
        "name": "Institute of Aeronautical Engineering (IARE), Hyderabad",
        "short": "IARE",
        "aliases": ["iare", "aeronautical engineering hyderabad"],
        "portal_url": "https://www.iare.ac.in/",
        "home_url": "https://www.iare.ac.in/",
        "regulations": ["BT23", "UG20", "R18"],
        "state": "Telangana",
    },
    {
        "id": "gctc",
        "name": "Geethanjali College of Engineering and Technology (GCET), Hyderabad",
        "short": "GCET",
        "aliases": ["gcet", "geethanjali", "gctc"],
        "portal_url": "https://www.geethanjaliinstitutions.com/",
        "home_url": "https://www.geethanjaliinstitutions.com/",
        "regulations": ["AR22", "AR20", "AR18"],
        "state": "Telangana",
    },
    {
        "id": "gnits",
        "name": "G. Narayanamma Institute of Technology & Science (GNITS), Hyderabad",
        "short": "GNITS",
        "aliases": ["gnits", "narayanamma"],
        "portal_url": "https://www.gnits.ac.in/",
        "home_url": "https://www.gnits.ac.in/",
        "regulations": ["R22", "R18"],
        "state": "Telangana",
    },
    {
        "id": "sru",
        "name": "SR University, Warangal",
        "short": "SR University",
        "aliases": ["sr university", "sru", "srec warangal"],
        "portal_url": "https://sru.edu.in/",
        "home_url": "https://sru.edu.in/",
        "regulations": ["R22", "R20"],
        "state": "Telangana",
    },
    {
        "id": "bmu_hyd",
        "name": "BITS Pilani — Hyderabad Campus",
        "short": "BITS Hyderabad",
        "aliases": ["bits hyderabad", "bits pilani hyderabad", "bphc"],
        "portal_url": "https://www.bits-pilani.ac.in/hyderabad/",
        "home_url": "https://www.bits-pilani.ac.in/hyderabad/",
        "regulations": ["B.E."],
        "state": "Telangana",
    },
    {
        "id": "mahindra",
        "name": "Mahindra University, Hyderabad",
        "short": "Mahindra Univ",
        "aliases": ["mahindra university", "ecole centrale"],
        "portal_url": "https://www.mahindrauniversity.edu.in/",
        "home_url": "https://www.mahindrauniversity.edu.in/",
        "regulations": ["B.Tech"],
        "state": "Telangana",
    },
    {
        "id": "ngit",
        "name": "Neil Gogte Institute of Technology (NGIT), Hyderabad",
        "short": "NGIT",
        "aliases": ["ngit", "neil gogte"],
        "portal_url": "https://ngit.ac.in/",
        "home_url": "https://ngit.ac.in/",
        "regulations": ["R22", "CBCS"],
        "state": "Telangana",
    },
    # --- ANDHRA PRADESH UNIVERSITIES & INSTITUTES ---
    {
        "id": "jntuk",
        "name": "Jawaharlal Nehru Technological University Kakinada (JNTUK)",
        "short": "JNTUK",
        "aliases": ["jntuk", "jntu kakinada", "jntuk college"],
        "portal_url": "https://www.jntuk.edu.in/syllabus/",
        "home_url": "https://www.jntuk.edu.in",
        "regulations": ["R23", "R20", "R19", "R16"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "jntua",
        "name": "Jawaharlal Nehru Technological University Anantapur (JNTUA)",
        "short": "JNTUA",
        "aliases": ["jntua", "jntu anantapur", "jntua college"],
        "portal_url": "https://www.jntua.ac.in/syllabus/",
        "home_url": "https://www.jntua.ac.in",
        "regulations": ["R23", "R20", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "jntugv",
        "name": "JNTUGV — Vizianagaram",
        "short": "JNTUGV",
        "aliases": ["jntugv", "jntu vizianagaram", "jntuv"],
        "portal_url": "https://jntugv.edu.in/",
        "home_url": "https://jntugv.edu.in/",
        "regulations": ["R23", "R20", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "au",
        "name": "Andhra University College of Engineering (AUCE), Visakhapatnam",
        "short": "Andhra Univ",
        "aliases": ["andhra university", "auce", "au vizag", "au visakhapatnam"],
        "portal_url": "https://www.andhrauniversity.edu.in/",
        "home_url": "https://www.andhrauniversity.edu.in/",
        "regulations": ["R22", "R20", "CBCS"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "svu",
        "name": "Sri Venkateswara University College of Engineering (SVUCE), Tirupati",
        "short": "SVU",
        "aliases": ["svu", "svuce", "sri venkateswara university"],
        "portal_url": "https://svuniversity.edu.in/",
        "home_url": "https://svuniversity.edu.in/",
        "regulations": ["R20", "CBCS"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "nitap",
        "name": "National Institute of Technology Andhra Pradesh (NIT AP)",
        "short": "NIT AP",
        "aliases": ["nit ap", "nit andhra", "nit tadepalligudem"],
        "portal_url": "https://www.nitandhra.ac.in/",
        "home_url": "https://www.nitandhra.ac.in/",
        "regulations": ["B.Tech"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "iittp",
        "name": "Indian Institute of Technology Tirupati (IIT Tirupati)",
        "short": "IIT Tirupati",
        "aliases": ["iittp", "iit tirupati"],
        "portal_url": "https://www.iittp.ac.in/",
        "home_url": "https://www.iittp.ac.in/",
        "regulations": ["B.Tech"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "klu",
        "name": "KL University (KLEF), Vijayawada / Guntur",
        "short": "KL University",
        "aliases": ["kl university", "klu", "klef", "koneru lakshmaiah"],
        "portal_url": "https://www.kluniversity.in/",
        "home_url": "https://www.kluniversity.in/",
        "regulations": ["Y23", "Y22", "Y21"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "vignan",
        "name": "Vignan's Foundation for Science, Technology & Research (VFSTR), Guntur",
        "short": "Vignan",
        "aliases": ["vignan", "vfstr", "vignan university", "vignan lara", "viit"],
        "portal_url": "https://vignan.ac.in/",
        "home_url": "https://vignan.ac.in/",
        "regulations": ["R22", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "srmap",
        "name": "SRM University AP, Amaravati",
        "short": "SRM AP",
        "aliases": ["srm ap", "srm amaravati"],
        "portal_url": "https://srmap.edu.in/",
        "home_url": "https://srmap.edu.in/",
        "regulations": ["B.Tech"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "vitap",
        "name": "VIT-AP University, Amaravati",
        "short": "VIT-AP",
        "aliases": ["vit ap", "vit-ap", "vit amaravati"],
        "portal_url": "https://vitap.ac.in/",
        "home_url": "https://vitap.ac.in/",
        "regulations": ["FFCS"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "gitam",
        "name": "GITAM (Deemed to be University), Visakhapatnam / Hyderabad",
        "short": "GITAM",
        "aliases": ["gitam", "gitam vizag", "gitam hyderabad"],
        "portal_url": "https://www.gitam.edu/",
        "home_url": "https://www.gitam.edu/",
        "regulations": ["B.Tech"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "vrsec",
        "name": "Velagapudi Ramakrishna Siddhartha Engineering College (VRSEC / Siddhartha Academy)",
        "short": "VRSEC",
        "aliases": ["vrsec", "vr siddhartha", "siddhartha engineering", "sahe"],
        "portal_url": "https://www.vrsiddhartha.ac.in/",
        "home_url": "https://www.vrsiddhartha.ac.in/",
        "regulations": ["VR23", "VR20", "VR17"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "gvp",
        "name": "Gayatri Vidya Parishad College of Engineering (GVPCE), Visakhapatnam",
        "short": "GVP",
        "aliases": ["gvp", "gvpce", "gayatri vidya parishad"],
        "portal_url": "https://www.gvpce.ac.in/",
        "home_url": "https://www.gvpce.ac.in/",
        "regulations": ["R22", "R20", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "rvrjc",
        "name": "RVR & JC College of Engineering, Guntur",
        "short": "RVR & JC",
        "aliases": ["rvr", "rvrjc", "rvr and jc", "rvr & jc"],
        "portal_url": "https://rvrjcce.ac.in/",
        "home_url": "https://rvrjcce.ac.in/",
        "regulations": ["R24", "R20", "R18"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "gprec",
        "name": "G. Pulla Reddy Engineering College (GPREC), Kurnool",
        "short": "GPREC",
        "aliases": ["gprec", "pulla reddy", "g pulla reddy"],
        "portal_url": "https://www.gprec.ac.in/",
        "home_url": "https://www.gprec.ac.in/",
        "regulations": ["R23", "R20", "R17"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "srkr",
        "name": "SRKR Engineering College, Bhimavaram",
        "short": "SRKR",
        "aliases": ["srkr", "srkrec", "sagi ramakrishnam raju"],
        "portal_url": "https://srkrec.edu.in/",
        "home_url": "https://srkrec.edu.in/",
        "regulations": ["R23", "R20", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "vishnu",
        "name": "Shri Vishnu Engineering College for Women (SVECW) / VIT Bhimavaram",
        "short": "Vishnu / SVECW",
        "aliases": ["svecw", "vishnu engineering", "vit bhimavaram"],
        "portal_url": "https://svecw.edu.in/",
        "home_url": "https://svecw.edu.in/",
        "regulations": ["R23", "R20", "R18"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "aditya",
        "name": "Aditya University / Aditya Engineering College, Surampalem",
        "short": "Aditya",
        "aliases": ["aditya university", "aditya engineering", "aec surampalem", "acet"],
        "portal_url": "https://adityauniversity.in/",
        "home_url": "https://adityauniversity.in/",
        "regulations": ["AR23", "AR20", "R20"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "rgukt_ap",
        "name": "RGUKT Nuzvid / RK Valley / Ongole / Srikakulam (IIIT AP)",
        "short": "RGUKT AP",
        "aliases": ["rgukt nuzvid", "iiit nuzvid", "rgukt rk valley", "iiit rk valley", "rgukt ongole"],
        "portal_url": "https://www.rgukt.in/",
        "home_url": "https://www.rgukt.in/",
        "regulations": ["E1-E4"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "mbu",
        "name": "Mohan Babu University (MBU / Sree Vidyanikethan), Tirupati",
        "short": "MBU / SVEC",
        "aliases": ["mbu", "mohan babu", "svec tirupati", "sree vidyanikethan"],
        "portal_url": "https://www.mbu.asia/",
        "home_url": "https://www.mbu.asia/",
        "regulations": ["MBU22", "SVEC20"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "anits",
        "name": "Anil Neerukonda Institute of Technology & Sciences (ANITS), Vizag",
        "short": "ANITS",
        "aliases": ["anits", "anil neerukonda"],
        "portal_url": "https://anits.edu.in/",
        "home_url": "https://anits.edu.in/",
        "regulations": ["R20", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "mvgr",
        "name": "MVGR College of Engineering, Vizianagaram",
        "short": "MVGR",
        "aliases": ["mvgr", "maharaj vijayaram"],
        "portal_url": "https://www.mvgrce.com/",
        "home_url": "https://www.mvgrce.com/",
        "regulations": ["A4", "A3", "R20"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "pvpsit",
        "name": "PVP Siddhartha Institute of Technology (PVPSIT), Vijayawada",
        "short": "PVPSIT",
        "aliases": ["pvpsit", "prasad v potluri"],
        "portal_url": "https://www.pvpsiddhartha.ac.in/",
        "home_url": "https://www.pvpsiddhartha.ac.in/",
        "regulations": ["PVP23", "PVP20"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "gmrit",
        "name": "GMR Institute of Technology (GMRIT), Rajam",
        "short": "GMRIT",
        "aliases": ["gmrit", "gmr institute"],
        "portal_url": "https://gmrit.edu.in/",
        "home_url": "https://gmrit.edu.in/",
        "regulations": ["AR23", "AR20"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "nbkr",
        "name": "NBKR Institute of Science and Technology, Vidyanagar",
        "short": "NBKR",
        "aliases": ["nbkr", "nbkrist"],
        "portal_url": "https://www.nbkrist.co.in/",
        "home_url": "https://www.nbkrist.co.in/",
        "regulations": ["R23", "R20"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "mit_mad",
        "name": "Madanapalle Institute of Technology & Science (MITS)",
        "short": "MITS Madanapalle",
        "aliases": ["mits", "madanapalle institute"],
        "portal_url": "https://mits.ac.in/",
        "home_url": "https://mits.ac.in/",
        "regulations": ["R23", "R20"],
        "state": "Andhra Pradesh",
    },
    # --- MAJOR NATIONAL UNIVERSITIES ---
    {
        "id": "anna",
        "name": "Anna University, Chennai",
        "short": "Anna Univ",
        "aliases": ["anna university", "anna univ", "ceg", "mit chennai"],
        "portal_url": "https://cac.annauniv.edu/",
        "home_url": "https://www.annauniv.edu",
        "regulations": ["R2021", "R2017", "R2025"],
        "state": "Tamil Nadu",
    },
    {
        "id": "vtu",
        "name": "Visvesvaraya Technological University (VTU)",
        "short": "VTU",
        "aliases": ["vtu", "visvesvaraya", "belagavi"],
        "portal_url": "https://vtu.ac.in/b-e-scheme-syllabus/",
        "home_url": "https://vtu.ac.in",
        "regulations": ["2022 Scheme", "2021 Scheme", "2018 Scheme"],
        "state": "Karnataka",
    },
    {
        "id": "aktu",
        "name": "Dr. A.P.J. Abdul Kalam Technical University (AKTU)",
        "short": "AKTU",
        "aliases": ["aktu", "uptu", "abdul kalam technical"],
        "portal_url": "https://aktu.ac.in/syllabus.html",
        "home_url": "https://aktu.ac.in",
        "regulations": ["AICTE", "NEP2020"],
        "state": "Uttar Pradesh",
    },
    {
        "id": "mu",
        "name": "University of Mumbai (MU)",
        "short": "Mumbai Univ",
        "aliases": ["mumbai university", "university of mumbai"],
        "portal_url": "https://mu.ac.in/syllabus",
        "home_url": "https://mu.ac.in",
        "regulations": ["Rev-2019 C-Scheme", "NEP2020"],
        "state": "Maharashtra",
    },
    {
        "id": "sppu",
        "name": "Savitribai Phule Pune University (SPPU)",
        "short": "SPPU",
        "aliases": ["sppu", "pune university", "savitribai phule"],
        "portal_url": "http://www.unipune.ac.in/university_files/syllabi.htm",
        "home_url": "http://www.unipune.ac.in",
        "regulations": ["2019 Pattern", "2024 Pattern"],
        "state": "Maharashtra",
    },
    {
        "id": "ktu",
        "name": "APJ Abdul Kalam Technological University (KTU)",
        "short": "KTU",
        "aliases": ["ktu", "kerala technological"],
        "portal_url": "https://ktu.edu.in/eu/acd/academicRegulations.htm",
        "home_url": "https://ktu.edu.in",
        "regulations": ["2019 Scheme", "2024 Scheme"],
        "state": "Kerala",
    },
    {
        "id": "gtu",
        "name": "Gujarat Technological University (GTU)",
        "short": "GTU",
        "aliases": ["gtu", "gujarat technological"],
        "portal_url": "https://syllabus.gtu.ac.in/",
        "home_url": "https://www.gtu.ac.in",
        "regulations": ["BE 2018", "NEP2020"],
        "state": "Gujarat",
    },
    {
        "id": "rgpv",
        "name": "Rajiv Gandhi Proudyogiki Vishwavidyalaya (RGPV)",
        "short": "RGPV",
        "aliases": ["rgpv", "rajiv gandhi proudyogiki"],
        "portal_url": "https://www.rgpv.ac.in/",
        "home_url": "https://www.rgpv.ac.in",
        "regulations": ["CBCS", "AICTE"],
        "state": "Madhya Pradesh",
    },
    {
        "id": "makaut",
        "name": "Maulana Abul Kalam Azad University of Technology (MAKAUT)",
        "short": "MAKAUT",
        "aliases": ["makaut", "wbut"],
        "portal_url": "https://makautwb.ac.in/page.php?id=340",
        "home_url": "https://makautwb.ac.in",
        "regulations": ["R18", "R21", "NEP2020"],
        "state": "West Bengal",
    },
    {
        "id": "bput",
        "name": "Biju Patnaik University of Technology (BPUT)",
        "short": "BPUT",
        "aliases": ["bput", "biju patnaik"],
        "portal_url": "https://www.bput.ac.in/syllabus.html",
        "home_url": "https://www.bput.ac.in",
        "regulations": ["CBCS"],
        "state": "Odisha",
    },
    {
        "id": "srm",
        "name": "SRM Institute of Science and Technology, Chennai",
        "short": "SRM Chennai",
        "aliases": ["srm", "srmist", "srm university", "srm chennai"],
        "portal_url": "https://www.srmist.edu.in/academics/engineering-and-technology/",
        "home_url": "https://www.srmist.edu.in",
        "regulations": ["R2021", "R2018"],
        "state": "Tamil Nadu",
    },
    {
        "id": "vit",
        "name": "Vellore Institute of Technology (VIT), Vellore / Chennai",
        "short": "VIT Vellore",
        "aliases": ["vit", "vit vellore", "vit chennai"],
        "portal_url": "https://vit.ac.in/academics/curriculum-and-syllabi",
        "home_url": "https://vit.ac.in",
        "regulations": ["FFCS"],
        "state": "Tamil Nadu",
    },
]

ROMAN_NUM = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII"}


def match_university_portal(college_name: str, affiliating_university: str = "") -> Optional[Dict[str, Any]]:
    """Find best matching official portal by college name or affiliating university."""
    for candidate in (college_name, affiliating_university):
        query = re.sub(r"[^a-z0-9\s]", " ", (candidate or "").lower()).strip()
        if not query:
            continue
        best: Optional[Tuple[int, Dict[str, Any]]] = None
        for portal in UNIVERSITY_PORTALS:
            score = 0
            for alias in portal["aliases"]:
                if alias == query:
                    score = max(score, 100)
                elif f" {alias} " in f" {query} ":
                    score = max(score, 80 + len(alias))
                elif alias in query and len(alias) >= 4:
                    score = max(score, 60 + len(alias))
            if query in portal["name"].lower() and len(query) >= 4:
                score = max(score, 50)
            if score > 0 and (best is None or score > best[0]):
                best = (score, portal)
        if best:
            return best[1]
    return None


def list_known_portals() -> List[Dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "short": p["short"],
            "state": p["state"],
            "regulations": p["regulations"],
            "portal_url": p["portal_url"],
            "community_added": False,
        }
        for p in UNIVERSITY_PORTALS
    ]


def _is_safe_public_url(url: str) -> Tuple[bool, str]:
    """Validate URL scheme and block private/loopback/link-local IPs to prevent SSRF."""
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False, "Invalid URL format."
    if parsed.scheme not in ("http", "https"):
        return False, "Only public http:// or https:// URLs are allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        return False, "Local or internal URLs are not allowed."
    if host.endswith(".local") or host.endswith(".internal"):
        return False, "Internal hostnames are not allowed."
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return False, "Could not resolve that website hostname."
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False, "URL resolves to a restricted network address."
        except ValueError:
            continue
    return True, ""


class _LinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[Dict[str, str]] = []
        self._href: Optional[str] = None
        self._text: List[str] = []
        self.text_parts: List[str] = []
        self._in_skip = False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._in_skip = True
            return
        if t == "a":
            href = dict(attrs).get("href")
            if href:
                self._href = href.strip()
                self._text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._in_skip = False
            return
        if t == "a" and self._href is not None:
            label = re.sub(r"\s+", " ", "".join(self._text)).strip()
            self.links.append({"href": self._href, "label": label[:120]})
            self._href = None
            self._text = []
        if t in ("p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4"):
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_skip:
            return
        if self._href is not None:
            self._text.append(data)
        cleaned = data.strip()
        if cleaned:
            self.text_parts.append(cleaned + " ")


def _safe_fetch_url(url: str) -> Tuple[bytes, str, str]:
    ok, reason = _is_safe_public_url(url)
    if not ok:
        raise ValueError(reason)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Nexbodh-SyllabusLookup/1.0 (Student Learning Tool)",
            "Accept": "application/pdf,text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
        },
    )
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECS) as resp:
        final_url = resp.geturl()
        ok2, reason2 = _is_safe_public_url(final_url)
        if not ok2:
            raise ValueError(reason2)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        chunks: List[bytes] = []
        total = 0
        while True:
            block = resp.read(65536)
            if not block:
                break
            total += len(block)
            if total > MAX_FETCH_BYTES:
                raise ValueError("Remote syllabus file exceeds the 10 MB limit.")
            chunks.append(block)
        return b"".join(chunks), ctype, final_url


def _score_link(label: str, href: str, department: str, regulation: str, year: int, semester: int) -> int:
    hay = f"{label} {href}".lower()
    overall_sem = (year - 1) * 2 + semester  # Year 3, Sem 1 -> overall 5
    score = 0
    if ".pdf" in href.lower():
        score += 25
    if "syllabus" in hay or "syllabi" in hay or "curriculum" in hay or "course" in hay:
        score += 30
    dept_low = (department or "").lower()
    if dept_low and re.search(rf"\b{re.escape(dept_low)}\b", hay):
        score += 25
    if dept_low == "cse" and ("computer science" in hay or "cs" in hay):
        score += 10
    reg_low = re.sub(r"[^a-z0-9]", "", (regulation or "").lower())
    if reg_low and reg_low in re.sub(r"[^a-z0-9]", "", hay):
        score += 25
    # Match both "3-1" / "III-I" AND overall "Sem 5"
    yr_rom = ROMAN_NUM.get(year, str(year)).lower()
    sem_rom = ROMAN_NUM.get(semester, str(semester)).lower()
    if f"{year}-{semester}" in hay or f"{year}_{semester}" in hay or f"{yr_rom}-{sem_rom}" in hay:
        score += 25
    if re.search(rf"\b(?:sem|semester)[- ]?(?:{overall_sem}|{ROMAN_NUM.get(overall_sem, '').lower()})\b", hay):
        score += 20
    if re.search(rf"\b(?:year|yr)[- ]?{year}\b", hay):
        score += 12
    if "b.tech" in hay or "btech" in hay or "b.e" in hay:
        score += 10
    return score


def lookup_syllabus_from_web(
    college_name: str,
    department: str,
    year_of_study: int,
    semester: int,
    regulation: str = "",
    syllabus_url: str = "",
    affiliating_university: str = "",
) -> Dict[str, Any]:
    """Resolve college/affiliating portal and safely retrieve syllabus PDF/page details."""
    clean_college = (college_name or "").strip()
    clean_url = (syllabus_url or "").strip()
    portal = match_university_portal(clean_college, affiliating_university)
    overall_sem = (year_of_study - 1) * 2 + semester

    result: Dict[str, Any] = {
        "college_name": portal["name"] if portal and not clean_url and len(clean_college) <= 10 else clean_college,
        "entered_college_name": clean_college,
        "university_name": portal["name"] if portal else (affiliating_university or ""),
        "department": (department or "CSE").strip().upper(),
        "year_of_study": year_of_study,
        "semester": semester,
        "overall_semester": overall_sem,
        "regulation": (regulation or "").strip().upper(),
        "portal_url": portal["portal_url"] if portal else "",
        "source_url": clean_url or (portal["portal_url"] if portal else ""),
        "known_regulations": portal["regulations"] if portal else [],
        "candidate_links": [],
        "fetch_status": "portal_matched" if portal else "manual_needed",
        "subjects": [],
        "total_subjects": 0,
        "total_topics": 0,
        "message": "",
    }

    serper_key = os.environ.get("SERPER_API_KEY", "").strip()
    if not clean_url and serper_key:
        try:
            import json as _json
            q = f"{clean_college} {regulation} {department} {year_of_study}-{semester} sem {overall_sem} syllabus pdf"
            payload = _json.dumps({"q": q, "num": 5}).encode("utf-8")
            req = urllib.request.Request(
                "https://google.serper.dev/search",
                data=payload,
                headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                sdata = _json.loads(resp.read().decode("utf-8"))
            for h in sdata.get("organic") or []:
                link = h.get("link") or ""
                if link:
                    result["candidate_links"].append({"label": h.get("title") or link, "url": link, "is_pdf": ".pdf" in link.lower()})
            if result["candidate_links"]:
                clean_url = result["candidate_links"][0]["url"]
                result["source_url"] = clean_url
        except Exception:
            pass

    target_url = clean_url or (portal["portal_url"] if portal else "")
    if not target_url:
        result["message"] = (
            "College not listed in our directory yet. Click \"Not listed? Add your college & upload PDF\" "
            "so it gets saved for you and future students from your college — or paste your official syllabus URL above."
        )
        return result

    try:
        body, ctype, final_url = _safe_fetch_url(target_url)
        result["source_url"] = final_url
    except Exception as exc:
        err_msg = str(exc)
        result["fetch_status"] = "portal_matched" if portal else "fetch_blocked"
        if portal:
            result["message"] = (
                f"Matched official portal: {portal['name']}. "
                f"Automated fetching was blocked ({err_msg[:90]}). "
                "Open the official link below, download your Year "
                f"{year_of_study} Sem {semester} ({year_of_study}-{semester}) PDF, and upload it in Option 1."
            )
        else:
            result["message"] = (
                f"Could not fetch that website automatically ({err_msg[:90]}). "
                "Download the syllabus PDF directly and upload it in Option 1."
            )
        return result

    if "application/pdf" in ctype or body[:4] == b"%PDF":
        try:
            parsed = parse_syllabus_pdf(
                body,
                filename=urllib.parse.urlparse(final_url).path.split("/")[-1] or "syllabus.pdf",
                year_of_study=year_of_study,
                semester=semester,
            )
            result["subjects"] = parsed["subjects"]
            result["total_subjects"] = parsed["total_subjects"]
            result["total_topics"] = parsed["total_topics"]
            result["text_preview"] = parsed.get("text_preview", "")
            if parsed.get("meta", {}).get("regulation_hint") and not result["regulation"]:
                result["regulation"] = parsed["meta"]["regulation_hint"]
            if parsed.get("subjects"):
                result["fetch_status"] = "fetched_pdf"
                result["message"] = (
                    f"Fetched and parsed {parsed['total_subjects']} subjects ({parsed['total_topics']} topics) "
                    "from the official syllabus PDF. Please confirm your college details and review before proceeding."
                )
            else:
                result["fetch_status"] = "pdf_needs_review"
                result["message"] = parsed.get("warning") or "Downloaded PDF — please review or add your subjects below."
            return result
        except Exception as exc:
            result["fetch_status"] = "fetch_blocked"
            result["message"] = f"Downloaded file could not be parsed as a syllabus PDF: {exc}"
            return result

    try:
        html_text = body.decode("utf-8", errors="ignore")
    except Exception:
        html_text = ""

    parser = _LinkExtractor()
    try:
        parser.feed(html_text)
    except Exception:
        pass

    plain_text = "".join(parser.text_parts)
    if re.search(r"(verify you are human|captcha|cloudflare|access denied|attention required)", plain_text[:1500], re.IGNORECASE):
        result["fetch_status"] = "portal_matched" if portal else "fetch_blocked"
        result["message"] = (
            "That college website uses bot/CAPTCHA verification, so Nexbodh cannot fetch it automatically. "
            "Open the official link directly, download your PDF, and upload it in Option 1."
        )
        return result

    scored_links: List[Tuple[int, Dict[str, Any]]] = []
    seen_urls = set()
    for lnk in parser.links:
        abs_url = urllib.parse.urljoin(final_url, lnk["href"])
        if not abs_url.startswith(("http://", "https://")) or abs_url in seen_urls:
            continue
        seen_urls.add(abs_url)
        sc = _score_link(lnk["label"], abs_url, department, regulation, year_of_study, semester)
        if sc >= 30:
            scored_links.append((sc, {"label": lnk["label"] or abs_url.split("/")[-1], "url": abs_url, "is_pdf": ".pdf" in abs_url.lower()}))

    scored_links.sort(key=lambda item: item[0], reverse=True)
    result["candidate_links"] = [item[1] for item in scored_links[:6]]

    if scored_links and scored_links[0][0] >= 65 and scored_links[0][1].get("is_pdf"):
        top_pdf = scored_links[0][1]["url"]
        try:
            pdf_bytes, ptype, pfinal = _safe_fetch_url(top_pdf)
            if "pdf" in ptype or pdf_bytes[:4] == b"%PDF":
                parsed = parse_syllabus_pdf(
                    pdf_bytes,
                    filename=pfinal.split("/")[-1] or "syllabus.pdf",
                    year_of_study=year_of_study,
                    semester=semester,
                )
                if parsed["subjects"]:
                    result["source_url"] = pfinal
                    result["subjects"] = parsed["subjects"]
                    result["total_subjects"] = parsed["total_subjects"]
                    result["total_topics"] = parsed["total_topics"]
                    result["fetch_status"] = "fetched_pdf"
                    result["message"] = (
                        f"Found and parsed {parsed['total_subjects']} subjects ({parsed['total_topics']} topics) "
                        "from the official website PDF. Please confirm your college details and syllabus below."
                    )
                    return result
        except Exception:
            pass

    parsed_html = parse_syllabus_text(
        plain_text,
        default_subject_name=f"{department} {year_of_study}-{semester}",
        year_of_study=year_of_study,
        semester=semester,
    )
    if parsed_html["subjects"]:
        result["subjects"] = parsed_html["subjects"]
        result["total_subjects"] = parsed_html["total_subjects"]
        result["total_topics"] = parsed_html["total_topics"]
        result["fetch_status"] = "fetched_page"
        result["message"] = (
            f"Extracted {parsed_html['total_subjects']} subjects from the college webpage. "
            "Please carefully verify your college details and edit any topics before proceeding."
        )
        return result

    if result["candidate_links"]:
        result["fetch_status"] = "portal_links_found"
        result["message"] = (
            f"Connected to {result['college_name']} and found {len(result['candidate_links'])} likely syllabus links below. "
            "Click a link to try parsing it, or download the PDF and upload it in Option 1."
        )
        return result

    result["fetch_status"] = "portal_matched" if portal else "manual_needed"
    result["message"] = (
        f"Reached {result['source_url']}, but could not find a matching Year {year_of_study} Sem {semester} ({year_of_study}-{semester}) "
        f"{department} syllabus automatically. Open the official link to grab your PDF and upload it in Option 1, or add your subjects below."
    )
    return result
