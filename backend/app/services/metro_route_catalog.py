"""Complete Delhi NCR Metro Network Catalog (DMRC + Noida Aqua + Rapid Metro) matching official network map."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple


# Walkway / Foot-Overbridge interchanges shown on the DMRC map between distinct station complexes
WALKWAY_INTERCHANGES: Dict[Tuple[str, str], List[Dict[str, str]]] = {
    ("Blue", "Noida Sector 52"): [
        {"station_name": "Noida Sector 51", "line_name": "Aqua", "line_code": "AQ", "display_name": "Aqua Line (Noida Metro)", "color": "#06B6D4"},
    ],
    ("Aqua", "Noida Sector 51"): [
        {"station_name": "Noida Sector 52", "line_name": "Blue", "line_code": "3", "display_name": "Blue Line", "color": "#2563EB"},
    ],
    ("Airport Express", "Dhaula Kuan"): [
        {"station_name": "Durgabai Deshmukh South Campus", "line_name": "Pink", "line_code": "7", "display_name": "Pink Line", "color": "#EC4899"},
    ],
    ("Pink", "Durgabai Deshmukh South Campus"): [
        {"station_name": "Dhaula Kuan", "line_name": "Airport Express", "line_code": "AE", "display_name": "Airport Express (Orange Line)", "color": "#F97316"},
    ],
}


METRO_LINES_DATA: List[Dict[str, Any]] = [
    {
        "line_code": "1",
        "line_name": "Red",
        "display_name": "Red Line",
        "color": "#EF4444",
        "operator": "DMRC",
        "frequency_min": "4–6 min",
        "official_length_km": 34.5,
        "stations": [
            {
                "name": "Rithala",
                "latitude": 28.72072,
                "longitude": 77.10713,
                "interchange_lines": []
            },
            {
                "name": "Rohini West",
                "latitude": 28.71483,
                "longitude": 77.11467,
                "interchange_lines": []
            },
            {
                "name": "Rohini East",
                "latitude": 28.7076,
                "longitude": 77.12591,
                "interchange_lines": []
            },
            {
                "name": "Pitampura",
                "latitude": 28.70317,
                "longitude": 77.13223,
                "interchange_lines": []
            },
            {
                "name": "Kohat Enclave",
                "latitude": 28.6981,
                "longitude": 77.14024,
                "interchange_lines": []
            },
            {
                "name": "Netaji Subhash Place",
                "latitude": 28.69591,
                "longitude": 77.15226,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Keshav Puram",
                "latitude": 28.68894,
                "longitude": 77.1616,
                "interchange_lines": []
            },
            {
                "name": "Kanhaiya Nagar",
                "latitude": 28.68254,
                "longitude": 77.16459,
                "interchange_lines": []
            },
            {
                "name": "Inderlok",
                "latitude": 28.67319,
                "longitude": 77.16994,
                "interchange_lines": [
                    "Green"
                ]
            },
            {
                "name": "Shastri Nagar",
                "latitude": 28.66999,
                "longitude": 77.18169,
                "interchange_lines": []
            },
            {
                "name": "Pratap Nagar",
                "latitude": 28.66662,
                "longitude": 77.19882,
                "interchange_lines": []
            },
            {
                "name": "Pul Bangash",
                "latitude": 28.66636,
                "longitude": 77.20727,
                "interchange_lines": []
            },
            {
                "name": "Tis Hazari",
                "latitude": 28.66711,
                "longitude": 77.21653,
                "interchange_lines": []
            },
            {
                "name": "Kashmere Gate",
                "latitude": 28.6675,
                "longitude": 77.2285,
                "interchange_lines": [
                    "Yellow",
                    "Violet"
                ]
            },
            {
                "name": "Shastri Park",
                "latitude": 28.668,
                "longitude": 77.24994,
                "interchange_lines": []
            },
            {
                "name": "Seelampur",
                "latitude": 28.66989,
                "longitude": 77.2667,
                "interchange_lines": []
            },
            {
                "name": "Welcome",
                "latitude": 28.6718,
                "longitude": 77.27756,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Shahdara",
                "latitude": 28.67345,
                "longitude": 77.28962,
                "interchange_lines": []
            },
            {
                "name": "Mansarovar Park",
                "latitude": 28.67544,
                "longitude": 77.30095,
                "interchange_lines": []
            },
            {
                "name": "Jhilmil",
                "latitude": 28.67579,
                "longitude": 77.31239,
                "interchange_lines": []
            },
            {
                "name": "Dilshad Garden",
                "latitude": 28.67592,
                "longitude": 77.32142,
                "interchange_lines": []
            },
            {
                "name": "Shaheed Nagar",
                "latitude": 28.67666,
                "longitude": 77.33392,
                "interchange_lines": []
            },
            {
                "name": "Raj Bagh",
                "latitude": 28.6772,
                "longitude": 77.3478,
                "interchange_lines": []
            },
            {
                "name": "Major Mohit Sharma",
                "latitude": 28.677611,
                "longitude": 77.358143,
                "interchange_lines": []
            },
            {
                "name": "Shyam Park",
                "latitude": 28.6781,
                "longitude": 77.3715,
                "interchange_lines": []
            },
            {
                "name": "Mohan Nagar",
                "latitude": 28.67854,
                "longitude": 77.384,
                "interchange_lines": []
            },
            {
                "name": "Arthala",
                "latitude": 28.676999,
                "longitude": 77.391892,
                "interchange_lines": []
            },
            {
                "name": "Hindon River",
                "latitude": 28.6735,
                "longitude": 77.4066,
                "interchange_lines": []
            },
            {
                "name": "Shaheed Sthal (New Bus Adda)",
                "latitude": 28.670611,
                "longitude": 77.415582,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "2",
        "line_name": "Yellow",
        "display_name": "Yellow Line",
        "color": "#EAB308",
        "operator": "DMRC",
        "frequency_min": "3–5 min",
        "official_length_km": 49.0,
        "stations": [
            {
                "name": "Samaypur Badli",
                "latitude": 28.7454,
                "longitude": 77.1352,
                "interchange_lines": []
            },
            {
                "name": "Rohini Sector 18-19",
                "latitude": 28.738348,
                "longitude": 77.139832,
                "interchange_lines": []
            },
            {
                "name": "Haiderpur Badli Mor",
                "latitude": 28.730121,
                "longitude": 77.149403,
                "interchange_lines": [
                    "Magenta-North"
                ]
            },
            {
                "name": "Jahangirpuri",
                "latitude": 28.72592,
                "longitude": 77.16267,
                "interchange_lines": []
            },
            {
                "name": "Adarsh Nagar",
                "latitude": 28.71642,
                "longitude": 77.17046,
                "interchange_lines": []
            },
            {
                "name": "Azadpur",
                "latitude": 28.7071,
                "longitude": 77.1788,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Model Town",
                "latitude": 28.70278,
                "longitude": 77.19363,
                "interchange_lines": []
            },
            {
                "name": "GTB Nagar",
                "latitude": 28.69785,
                "longitude": 77.20722,
                "interchange_lines": []
            },
            {
                "name": "Vishwavidyalaya",
                "latitude": 28.6948,
                "longitude": 77.21483,
                "interchange_lines": []
            },
            {
                "name": "Vidhan Sabha",
                "latitude": 28.68802,
                "longitude": 77.2214,
                "interchange_lines": []
            },
            {
                "name": "Civil Lines",
                "latitude": 28.676851,
                "longitude": 77.22503,
                "interchange_lines": []
            },
            {
                "name": "Kashmere Gate",
                "latitude": 28.6675,
                "longitude": 77.2285,
                "interchange_lines": [
                    "Red",
                    "Violet"
                ]
            },
            {
                "name": "Chandni Chowk",
                "latitude": 28.65785,
                "longitude": 77.23014,
                "interchange_lines": []
            },
            {
                "name": "Chawri Bazar",
                "latitude": 28.64931,
                "longitude": 77.22637,
                "interchange_lines": []
            },
            {
                "name": "New Delhi",
                "latitude": 28.6431,
                "longitude": 77.2223,
                "interchange_lines": [
                    "Airport Express"
                ]
            },
            {
                "name": "Rajiv Chowk",
                "latitude": 28.6328,
                "longitude": 77.2197,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Patel Chowk",
                "latitude": 28.62295,
                "longitude": 77.21389,
                "interchange_lines": []
            },
            {
                "name": "Central Secretariat",
                "latitude": 28.6146,
                "longitude": 77.2119,
                "interchange_lines": [
                    "Violet"
                ]
            },
            {
                "name": "Udyog Bhawan",
                "latitude": 28.61166,
                "longitude": 77.21198,
                "interchange_lines": []
            },
            {
                "name": "Lok Kalyan Marg",
                "latitude": 28.59726,
                "longitude": 77.21088,
                "interchange_lines": []
            },
            {
                "name": "Jor Bagh",
                "latitude": 28.58708,
                "longitude": 77.21209,
                "interchange_lines": []
            },
            {
                "name": "Dilli Haat - INA",
                "latitude": 28.5744,
                "longitude": 77.2098,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "AIIMS",
                "latitude": 28.5683,
                "longitude": 77.2078,
                "interchange_lines": []
            },
            {
                "name": "Green Park",
                "latitude": 28.55979,
                "longitude": 77.20682,
                "interchange_lines": []
            },
            {
                "name": "Hauz Khas",
                "latitude": 28.5431,
                "longitude": 77.2064,
                "interchange_lines": [
                    "Magenta"
                ]
            },
            {
                "name": "Malviya Nagar",
                "latitude": 28.52798,
                "longitude": 77.20565,
                "interchange_lines": []
            },
            {
                "name": "Saket",
                "latitude": 28.5206,
                "longitude": 77.20138,
                "interchange_lines": []
            },
            {
                "name": "Qutab Minar",
                "latitude": 28.51302,
                "longitude": 77.18648,
                "interchange_lines": []
            },
            {
                "name": "Chhatarpur",
                "latitude": 28.50671,
                "longitude": 77.17484,
                "interchange_lines": []
            },
            {
                "name": "Sultanpur",
                "latitude": 28.49927,
                "longitude": 77.16153,
                "interchange_lines": []
            },
            {
                "name": "Ghitorni",
                "latitude": 28.49383,
                "longitude": 77.14922,
                "interchange_lines": []
            },
            {
                "name": "Arjan Garh",
                "latitude": 28.48076,
                "longitude": 77.12583,
                "interchange_lines": []
            },
            {
                "name": "Guru Dronacharya",
                "latitude": 28.48203,
                "longitude": 77.10232,
                "interchange_lines": []
            },
            {
                "name": "Sikanderpur",
                "latitude": 28.482,
                "longitude": 77.0932,
                "interchange_lines": [
                    "Rapid Metro"
                ]
            },
            {
                "name": "MG Road",
                "latitude": 28.47957,
                "longitude": 77.08006,
                "interchange_lines": []
            },
            {
                "name": "IFFCO Chowk",
                "latitude": 28.47209,
                "longitude": 77.07175,
                "interchange_lines": []
            },
            {
                "name": "Millennium City Centre Gurugram",
                "latitude": 28.4593,
                "longitude": 77.0726,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "3",
        "line_name": "Blue",
        "display_name": "Blue Line",
        "color": "#2563EB",
        "operator": "DMRC",
        "frequency_min": "3–5 min",
        "official_length_km": 56.1,
        "stations": [
            {
                "name": "Dwarka Sector 21",
                "latitude": 28.55226,
                "longitude": 77.05828,
                "interchange_lines": [
                    "Airport Express"
                ]
            },
            {
                "name": "Dwarka Sector 8",
                "latitude": 28.56583,
                "longitude": 77.06706,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 9",
                "latitude": 28.57487,
                "longitude": 77.06454,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 10",
                "latitude": 28.58068,
                "longitude": 77.05682,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 11",
                "latitude": 28.58657,
                "longitude": 77.04929,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 12",
                "latitude": 28.59232,
                "longitude": 77.04051,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 13",
                "latitude": 28.59722,
                "longitude": 77.03326,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 14",
                "latitude": 28.60223,
                "longitude": 77.02588,
                "interchange_lines": []
            },
            {
                "name": "Dwarka",
                "latitude": 28.61564,
                "longitude": 77.02197,
                "interchange_lines": [
                    "Grey"
                ]
            },
            {
                "name": "Dwarka Mor",
                "latitude": 28.61932,
                "longitude": 77.03326,
                "interchange_lines": []
            },
            {
                "name": "Nawada",
                "latitude": 28.62025,
                "longitude": 77.04514,
                "interchange_lines": []
            },
            {
                "name": "Uttam Nagar West",
                "latitude": 28.62481,
                "longitude": 77.0653,
                "interchange_lines": []
            },
            {
                "name": "Uttam Nagar East",
                "latitude": 28.62177,
                "longitude": 77.05585,
                "interchange_lines": []
            },
            {
                "name": "Janakpuri West",
                "latitude": 28.6294,
                "longitude": 77.0777,
                "interchange_lines": [
                    "Magenta"
                ]
            },
            {
                "name": "Janakpuri East",
                "latitude": 28.63305,
                "longitude": 77.08669,
                "interchange_lines": []
            },
            {
                "name": "Tilak Nagar",
                "latitude": 28.63657,
                "longitude": 77.09648,
                "interchange_lines": []
            },
            {
                "name": "Subhash Nagar",
                "latitude": 28.64039,
                "longitude": 77.10495,
                "interchange_lines": []
            },
            {
                "name": "Tagore Garden",
                "latitude": 28.64379,
                "longitude": 77.11284,
                "interchange_lines": []
            },
            {
                "name": "Rajouri Garden",
                "latitude": 28.6492,
                "longitude": 77.1226,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Ramesh Nagar",
                "latitude": 28.65274,
                "longitude": 77.13164,
                "interchange_lines": []
            },
            {
                "name": "Moti Nagar",
                "latitude": 28.65784,
                "longitude": 77.14248,
                "interchange_lines": []
            },
            {
                "name": "Kirti Nagar",
                "latitude": 28.6558,
                "longitude": 77.1511,
                "interchange_lines": [
                    "Green-Branch"
                ]
            },
            {
                "name": "Shadipur",
                "latitude": 28.6516,
                "longitude": 77.15824,
                "interchange_lines": []
            },
            {
                "name": "Patel Nagar",
                "latitude": 28.64498,
                "longitude": 77.16929,
                "interchange_lines": []
            },
            {
                "name": "Rajendra Place",
                "latitude": 28.6425,
                "longitude": 77.17815,
                "interchange_lines": []
            },
            {
                "name": "Karol Bagh",
                "latitude": 28.644,
                "longitude": 77.18855,
                "interchange_lines": []
            },
            {
                "name": "Jhandewalan",
                "latitude": 28.64427,
                "longitude": 77.19988,
                "interchange_lines": []
            },
            {
                "name": "RK Ashram Marg",
                "latitude": 28.63923,
                "longitude": 77.2084,
                "interchange_lines": []
            },
            {
                "name": "Rajiv Chowk",
                "latitude": 28.6328,
                "longitude": 77.2197,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "Barakhamba Road",
                "latitude": 28.63003,
                "longitude": 77.22436,
                "interchange_lines": []
            },
            {
                "name": "Mandi House",
                "latitude": 28.6258,
                "longitude": 77.2341,
                "interchange_lines": [
                    "Violet"
                ]
            },
            {
                "name": "Supreme Court",
                "latitude": 28.62342,
                "longitude": 77.2425,
                "interchange_lines": []
            },
            {
                "name": "Indraprastha",
                "latitude": 28.62051,
                "longitude": 77.24993,
                "interchange_lines": []
            },
            {
                "name": "Yamuna Bank",
                "latitude": 28.6241,
                "longitude": 77.2638,
                "interchange_lines": [
                    "Blue-Branch"
                ]
            },
            {
                "name": "Akshardham",
                "latitude": 28.61806,
                "longitude": 77.27869,
                "interchange_lines": []
            },
            {
                "name": "Mayur Vihar-I",
                "latitude": 28.6047,
                "longitude": 77.2947,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Mayur Vihar Extension",
                "latitude": 28.594158,
                "longitude": 77.294589,
                "interchange_lines": []
            },
            {
                "name": "New Ashok Nagar",
                "latitude": 28.58916,
                "longitude": 77.30204,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 15",
                "latitude": 28.58512,
                "longitude": 77.31139,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 16",
                "latitude": 28.57819,
                "longitude": 77.31757,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 18",
                "latitude": 28.57081,
                "longitude": 77.32612,
                "interchange_lines": []
            },
            {
                "name": "Botanical Garden",
                "latitude": 28.5641,
                "longitude": 77.3342,
                "interchange_lines": [
                    "Magenta"
                ]
            },
            {
                "name": "Golf Course",
                "latitude": 28.56714,
                "longitude": 77.34598,
                "interchange_lines": []
            },
            {
                "name": "Noida City Centre",
                "latitude": 28.57466,
                "longitude": 77.35608,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 34",
                "latitude": 28.58025,
                "longitude": 77.36349,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 52",
                "latitude": 28.58671,
                "longitude": 77.37289,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 61",
                "latitude": 28.5981,
                "longitude": 77.3721,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 59",
                "latitude": 28.6065,
                "longitude": 77.3727,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 62",
                "latitude": 28.61699,
                "longitude": 77.37359,
                "interchange_lines": []
            },
            {
                "name": "Noida Electronic City",
                "latitude": 28.6289,
                "longitude": 77.3751,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "4",
        "line_name": "Blue-Branch",
        "display_name": "Blue Line (Vaishali Branch)",
        "color": "#2563EB",
        "operator": "DMRC",
        "frequency_min": "6–8 min",
        "official_length_km": 8.5,
        "stations": [
            {
                "name": "Yamuna Bank",
                "latitude": 28.6241,
                "longitude": 77.2638,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Laxmi Nagar",
                "latitude": 28.63064,
                "longitude": 77.27749,
                "interchange_lines": []
            },
            {
                "name": "Nirman Vihar",
                "latitude": 28.63663,
                "longitude": 77.28683,
                "interchange_lines": []
            },
            {
                "name": "Preet Vihar",
                "latitude": 28.64171,
                "longitude": 77.29543,
                "interchange_lines": []
            },
            {
                "name": "Karkardooma",
                "latitude": 28.64849,
                "longitude": 77.30558,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Anand Vihar ISBT",
                "latitude": 28.6472,
                "longitude": 77.3156,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Kaushambi",
                "latitude": 28.64544,
                "longitude": 77.32432,
                "interchange_lines": []
            },
            {
                "name": "Vaishali",
                "latitude": 28.64997,
                "longitude": 77.33974,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "5",
        "line_name": "Green",
        "display_name": "Green Line",
        "color": "#16A34A",
        "operator": "DMRC",
        "frequency_min": "5–8 min",
        "official_length_km": 26.7,
        "stations": [
            {
                "name": "Inderlok",
                "latitude": 28.67319,
                "longitude": 77.16994,
                "interchange_lines": [
                    "Red"
                ]
            },
            {
                "name": "Ashok Park Main",
                "latitude": 28.67161,
                "longitude": 77.15529,
                "interchange_lines": [
                    "Green-Branch"
                ]
            },
            {
                "name": "Punjabi Bagh",
                "latitude": 28.67289,
                "longitude": 77.14614,
                "interchange_lines": []
            },
            {
                "name": "Punjabi Bagh West",
                "latitude": 28.67032,
                "longitude": 77.14209,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Shivaji Park",
                "latitude": 28.6749,
                "longitude": 77.13056,
                "interchange_lines": []
            },
            {
                "name": "Madipur",
                "latitude": 28.67734,
                "longitude": 77.11965,
                "interchange_lines": []
            },
            {
                "name": "Paschim Vihar East",
                "latitude": 28.6773,
                "longitude": 77.11228,
                "interchange_lines": []
            },
            {
                "name": "Paschim Vihar West",
                "latitude": 28.67855,
                "longitude": 77.10227,
                "interchange_lines": []
            },
            {
                "name": "Peera Garhi",
                "latitude": 28.67959,
                "longitude": 77.09261,
                "interchange_lines": []
            },
            {
                "name": "Udyog Nagar",
                "latitude": 28.6809,
                "longitude": 77.08077,
                "interchange_lines": []
            },
            {
                "name": "Maharaja Surajmal Stadium",
                "latitude": 28.6818,
                "longitude": 77.07385,
                "interchange_lines": []
            },
            {
                "name": "Nangloi",
                "latitude": 28.68231,
                "longitude": 77.06471,
                "interchange_lines": []
            },
            {
                "name": "Nangloi Railway Station",
                "latitude": 28.68208,
                "longitude": 77.05596,
                "interchange_lines": []
            },
            {
                "name": "Rajdhani Park",
                "latitude": 28.68221,
                "longitude": 77.04381,
                "interchange_lines": []
            },
            {
                "name": "Mundka",
                "latitude": 28.68321,
                "longitude": 77.03133,
                "interchange_lines": []
            },
            {
                "name": "Mundka Industrial Area (MIA)",
                "latitude": 28.683449,
                "longitude": 77.017133,
                "interchange_lines": []
            },
            {
                "name": "Ghevra",
                "latitude": 28.685238,
                "longitude": 76.996159,
                "interchange_lines": []
            },
            {
                "name": "Tikri Kalan",
                "latitude": 28.686866,
                "longitude": 76.977207,
                "interchange_lines": []
            },
            {
                "name": "Tikri Border",
                "latitude": 28.688025,
                "longitude": 76.964083,
                "interchange_lines": []
            },
            {
                "name": "Pandit Shree Ram Sharma",
                "latitude": 28.689281,
                "longitude": 76.951199,
                "interchange_lines": []
            },
            {
                "name": "Bahadurgarh City",
                "latitude": 28.690785,
                "longitude": 76.935485,
                "interchange_lines": []
            },
            {
                "name": "Brig. Hoshiar Singh",
                "latitude": 28.69746,
                "longitude": 76.919203,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "5A",
        "line_name": "Green-Branch",
        "display_name": "Green Line (Kirti Nagar Branch)",
        "color": "#16A34A",
        "operator": "DMRC",
        "frequency_min": "6–10 min",
        "official_length_km": 2.1,
        "stations": [
            {
                "name": "Ashok Park Main",
                "latitude": 28.67161,
                "longitude": 77.15529,
                "interchange_lines": [
                    "Green"
                ]
            },
            {
                "name": "Satguru Ram Singh Marg",
                "latitude": 28.66199,
                "longitude": 77.15748,
                "interchange_lines": []
            },
            {
                "name": "Kirti Nagar",
                "latitude": 28.6558,
                "longitude": 77.1511,
                "interchange_lines": [
                    "Blue"
                ]
            }
        ]
    },
    {
        "line_code": "6",
        "line_name": "Violet",
        "display_name": "Violet Line",
        "color": "#7C3AED",
        "operator": "DMRC",
        "frequency_min": "4–6 min",
        "official_length_km": 46.3,
        "stations": [
            {
                "name": "Kashmere Gate",
                "latitude": 28.6675,
                "longitude": 77.2285,
                "interchange_lines": [
                    "Red",
                    "Yellow"
                ]
            },
            {
                "name": "Lal Quila",
                "latitude": 28.658479,
                "longitude": 77.236612,
                "interchange_lines": []
            },
            {
                "name": "Jama Masjid",
                "latitude": 28.65001,
                "longitude": 77.237676,
                "interchange_lines": []
            },
            {
                "name": "Delhi Gate",
                "latitude": 28.639204,
                "longitude": 77.240782,
                "interchange_lines": []
            },
            {
                "name": "ITO",
                "latitude": 28.630509,
                "longitude": 77.241436,
                "interchange_lines": []
            },
            {
                "name": "Mandi House",
                "latitude": 28.6258,
                "longitude": 77.2341,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Janpath",
                "latitude": 28.6267,
                "longitude": 77.2192,
                "interchange_lines": []
            },
            {
                "name": "Central Secretariat",
                "latitude": 28.6146,
                "longitude": 77.2119,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "Khan Market",
                "latitude": 28.60276,
                "longitude": 77.22829,
                "interchange_lines": []
            },
            {
                "name": "JLN Stadium",
                "latitude": 28.5904,
                "longitude": 77.23326,
                "interchange_lines": []
            },
            {
                "name": "Jangpura",
                "latitude": 28.5843,
                "longitude": 77.23766,
                "interchange_lines": []
            },
            {
                "name": "Lajpat Nagar",
                "latitude": 28.5703,
                "longitude": 77.2372,
                "interchange_lines": [
                    "Pink"
                ]
            },
            {
                "name": "Moolchand",
                "latitude": 28.56417,
                "longitude": 77.23423,
                "interchange_lines": []
            },
            {
                "name": "Kailash Colony",
                "latitude": 28.55527,
                "longitude": 77.24205,
                "interchange_lines": []
            },
            {
                "name": "Nehru Place",
                "latitude": 28.55148,
                "longitude": 77.25154,
                "interchange_lines": []
            },
            {
                "name": "Kalkaji Mandir",
                "latitude": 28.5494,
                "longitude": 77.2606,
                "interchange_lines": [
                    "Magenta"
                ]
            },
            {
                "name": "Govindpuri",
                "latitude": 28.54451,
                "longitude": 77.26401,
                "interchange_lines": []
            },
            {
                "name": "Harkesh Nagar Okhla",
                "latitude": 28.54292,
                "longitude": 77.27504,
                "interchange_lines": []
            },
            {
                "name": "Jasola Apollo",
                "latitude": 28.53824,
                "longitude": 77.28319,
                "interchange_lines": []
            },
            {
                "name": "Sarita Vihar",
                "latitude": 28.52878,
                "longitude": 77.28826,
                "interchange_lines": []
            },
            {
                "name": "Mohan Estate",
                "latitude": 28.51938,
                "longitude": 77.29388,
                "interchange_lines": []
            },
            {
                "name": "Tughlakabad",
                "latitude": 28.50254,
                "longitude": 77.2993,
                "interchange_lines": []
            },
            {
                "name": "Badarpur Border",
                "latitude": 28.49334,
                "longitude": 77.30307,
                "interchange_lines": []
            },
            {
                "name": "Sarai",
                "latitude": 28.4775,
                "longitude": 77.3057,
                "interchange_lines": []
            },
            {
                "name": "NHPC Chowk",
                "latitude": 28.4577,
                "longitude": 77.3069,
                "interchange_lines": []
            },
            {
                "name": "Mewala Maharajpur",
                "latitude": 28.441875,
                "longitude": 77.3023,
                "interchange_lines": []
            },
            {
                "name": "Sector 28 Faridabad",
                "latitude": 28.4381,
                "longitude": 77.3089,
                "interchange_lines": []
            },
            {
                "name": "Badkal Mor",
                "latitude": 28.422814,
                "longitude": 77.310278,
                "interchange_lines": []
            },
            {
                "name": "Old Faridabad",
                "latitude": 28.4165,
                "longitude": 77.3111,
                "interchange_lines": []
            },
            {
                "name": "Neelam Chowk Ajronda",
                "latitude": 28.397482,
                "longitude": 77.31236,
                "interchange_lines": []
            },
            {
                "name": "Bata Chowk",
                "latitude": 28.385836,
                "longitude": 77.313462,
                "interchange_lines": []
            },
            {
                "name": "Escorts Mujesar",
                "latitude": 28.370234,
                "longitude": 77.31492,
                "interchange_lines": []
            },
            {
                "name": "Sant Surdas - Sihi",
                "latitude": 28.354651,
                "longitude": 77.316226,
                "interchange_lines": []
            },
            {
                "name": "Raja Nahar Singh (Ballabhgarh)",
                "latitude": 28.340019,
                "longitude": 77.316428,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "7",
        "line_name": "Pink",
        "display_name": "Pink Line",
        "color": "#EC4899",
        "operator": "DMRC",
        "frequency_min": "5–7 min",
        "official_length_km": 59.0,
        "stations": [
            {
                "name": "Majlis Park",
                "latitude": 28.724431,
                "longitude": 77.181964,
                "interchange_lines": [
                    "Pink-North",
                    "Magenta-North"
                ]
            },
            {
                "name": "Azadpur",
                "latitude": 28.7071,
                "longitude": 77.1788,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "Shalimar Bagh",
                "latitude": 28.717453,
                "longitude": 77.150867,
                "interchange_lines": []
            },
            {
                "name": "Netaji Subhash Place",
                "latitude": 28.69591,
                "longitude": 77.15226,
                "interchange_lines": [
                    "Red"
                ]
            },
            {
                "name": "Shakurpur",
                "latitude": 28.685767,
                "longitude": 77.149609,
                "interchange_lines": []
            },
            {
                "name": "Punjabi Bagh West",
                "latitude": 28.67032,
                "longitude": 77.14209,
                "interchange_lines": [
                    "Green"
                ]
            },
            {
                "name": "ESI-Basaidarapur",
                "latitude": 28.658074,
                "longitude": 77.127268,
                "interchange_lines": []
            },
            {
                "name": "Rajouri Garden",
                "latitude": 28.6492,
                "longitude": 77.1226,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Mayapuri",
                "latitude": 28.637179,
                "longitude": 77.129733,
                "interchange_lines": []
            },
            {
                "name": "Naraina Vihar",
                "latitude": 28.627337,
                "longitude": 77.140317,
                "interchange_lines": []
            },
            {
                "name": "Delhi Cantt",
                "latitude": 28.593833,
                "longitude": 77.134979,
                "interchange_lines": []
            },
            {
                "name": "Durgabai Deshmukh South Campus",
                "latitude": 28.589438,
                "longitude": 77.169082,
                "interchange_lines": []
            },
            {
                "name": "Sir M. Vishweshwaraiah Moti Bagh",
                "latitude": 28.578533,
                "longitude": 77.175741,
                "interchange_lines": []
            },
            {
                "name": "Bhikaji Cama Place",
                "latitude": 28.5679,
                "longitude": 77.187016,
                "interchange_lines": []
            },
            {
                "name": "Sarojini Nagar",
                "latitude": 28.574157,
                "longitude": 77.19537,
                "interchange_lines": []
            },
            {
                "name": "Dilli Haat - INA",
                "latitude": 28.5744,
                "longitude": 77.2098,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "South Extension",
                "latitude": 28.5701,
                "longitude": 77.2198,
                "interchange_lines": []
            },
            {
                "name": "Lajpat Nagar",
                "latitude": 28.5703,
                "longitude": 77.2372,
                "interchange_lines": [
                    "Violet"
                ]
            },
            {
                "name": "Vinobapuri",
                "latitude": 28.566976,
                "longitude": 77.249191,
                "interchange_lines": []
            },
            {
                "name": "Ashram",
                "latitude": 28.572423,
                "longitude": 77.258598,
                "interchange_lines": []
            },
            {
                "name": "Sarai Kale Khan - Nizamuddin",
                "latitude": 28.588749,
                "longitude": 77.257249,
                "interchange_lines": []
            },
            {
                "name": "Mayur Vihar-I",
                "latitude": 28.6047,
                "longitude": 77.2947,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Mayur Vihar Pocket-I",
                "latitude": 28.605862,
                "longitude": 77.298702,
                "interchange_lines": []
            },
            {
                "name": "Trilokpuri-Sanjay Lake",
                "latitude": 28.613453,
                "longitude": 77.308855,
                "interchange_lines": []
            },
            {
                "name": "East Vinod Nagar-Mayur Vihar-II",
                "latitude": 28.620044,
                "longitude": 77.305407,
                "interchange_lines": []
            },
            {
                "name": "Mandawali-West Vinod Nagar",
                "latitude": 28.624971,
                "longitude": 77.304491,
                "interchange_lines": []
            },
            {
                "name": "IP Extension",
                "latitude": 28.628899,
                "longitude": 77.310198,
                "interchange_lines": []
            },
            {
                "name": "Anand Vihar ISBT",
                "latitude": 28.6472,
                "longitude": 77.3156,
                "interchange_lines": [
                    "Blue-Branch"
                ]
            },
            {
                "name": "Karkardooma",
                "latitude": 28.64849,
                "longitude": 77.30558,
                "interchange_lines": [
                    "Blue-Branch"
                ]
            },
            {
                "name": "Karkardooma Court",
                "latitude": 28.6536,
                "longitude": 77.29579,
                "interchange_lines": []
            },
            {
                "name": "Krishna Nagar",
                "latitude": 28.657846,
                "longitude": 77.290185,
                "interchange_lines": []
            },
            {
                "name": "East Azad Nagar",
                "latitude": 28.664696,
                "longitude": 77.284881,
                "interchange_lines": []
            },
            {
                "name": "Welcome",
                "latitude": 28.6718,
                "longitude": 77.27756,
                "interchange_lines": [
                    "Red"
                ]
            },
            {
                "name": "Jafrabad",
                "latitude": 28.682682,
                "longitude": 77.274805,
                "interchange_lines": []
            },
            {
                "name": "Maujpur-Babarpur",
                "latitude": 28.691978,
                "longitude": 77.279624,
                "interchange_lines": [
                    "Pink-North"
                ]
            },
            {
                "name": "Gokulpuri",
                "latitude": 28.702475,
                "longitude": 77.286125,
                "interchange_lines": []
            },
            {
                "name": "Johri Enclave",
                "latitude": 28.71288,
                "longitude": 77.286125,
                "interchange_lines": []
            },
            {
                "name": "Shiv Vihar",
                "latitude": 28.72168,
                "longitude": 77.28947,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "7A",
        "line_name": "Pink-North",
        "display_name": "Pink Line (Majlis Park – Maujpur Ring)",
        "color": "#EC4899",
        "operator": "DMRC",
        "frequency_min": "6–8 min",
        "official_length_km": 12.5,
        "stations": [
            {
                "name": "Majlis Park",
                "latitude": 28.724431,
                "longitude": 77.181964,
                "interchange_lines": [
                    "Pink",
                    "Magenta-North"
                ]
            },
            {
                "name": "Burari",
                "latitude": 28.7298,
                "longitude": 77.19951,
                "interchange_lines": []
            },
            {
                "name": "Jharoda Majra",
                "latitude": 28.72487,
                "longitude": 77.21363,
                "interchange_lines": []
            },
            {
                "name": "Jagatpur Village",
                "latitude": 28.74108,
                "longitude": 77.21779,
                "interchange_lines": []
            },
            {
                "name": "Soorghat",
                "latitude": 28.71028,
                "longitude": 77.22748,
                "interchange_lines": []
            },
            {
                "name": "Sonia Vihar",
                "latitude": 28.7216,
                "longitude": 77.2555,
                "interchange_lines": []
            },
            {
                "name": "Khajuri Khas",
                "latitude": 28.7047,
                "longitude": 77.2624,
                "interchange_lines": []
            },
            {
                "name": "Bhajanpura",
                "latitude": 28.70069,
                "longitude": 77.26091,
                "interchange_lines": []
            },
            {
                "name": "Yamuna Vihar",
                "latitude": 28.70235,
                "longitude": 77.27763,
                "interchange_lines": []
            },
            {
                "name": "Maujpur-Babarpur",
                "latitude": 28.691978,
                "longitude": 77.279624,
                "interchange_lines": [
                    "Pink"
                ]
            }
        ]
    },
    {
        "line_code": "8",
        "line_name": "Magenta",
        "display_name": "Magenta Line",
        "color": "#DB2777",
        "operator": "DMRC",
        "frequency_min": "4–6 min",
        "official_length_km": 39.3,
        "stations": [
            {
                "name": "Krishna Park Extension",
                "latitude": 28.6411,
                "longitude": 77.0826,
                "interchange_lines": []
            },
            {
                "name": "Janakpuri West",
                "latitude": 28.6294,
                "longitude": 77.0777,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Dabri Mor-Janakpuri South",
                "latitude": 28.615755,
                "longitude": 77.085178,
                "interchange_lines": []
            },
            {
                "name": "Dashrathpuri",
                "latitude": 28.601875,
                "longitude": 77.082356,
                "interchange_lines": []
            },
            {
                "name": "Palam",
                "latitude": 28.591893,
                "longitude": 77.082824,
                "interchange_lines": []
            },
            {
                "name": "Sadar Bazar Cantonment",
                "latitude": 28.577151,
                "longitude": 77.111153,
                "interchange_lines": []
            },
            {
                "name": "Terminal 1 IGI Airport",
                "latitude": 28.56535,
                "longitude": 77.12239,
                "interchange_lines": []
            },
            {
                "name": "Shankar Vihar",
                "latitude": 28.557439,
                "longitude": 77.139665,
                "interchange_lines": []
            },
            {
                "name": "Vasant Vihar",
                "latitude": 28.560691,
                "longitude": 77.160791,
                "interchange_lines": []
            },
            {
                "name": "Munirka",
                "latitude": 28.554886,
                "longitude": 77.171084,
                "interchange_lines": []
            },
            {
                "name": "RK Puram",
                "latitude": 28.551426,
                "longitude": 77.184701,
                "interchange_lines": []
            },
            {
                "name": "IIT Delhi",
                "latitude": 28.544788,
                "longitude": 77.18987,
                "interchange_lines": []
            },
            {
                "name": "Hauz Khas",
                "latitude": 28.5431,
                "longitude": 77.2064,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "Panchsheel Park",
                "latitude": 28.543353,
                "longitude": 77.214076,
                "interchange_lines": []
            },
            {
                "name": "Chirag Delhi",
                "latitude": 28.538141,
                "longitude": 77.228069,
                "interchange_lines": []
            },
            {
                "name": "Greater Kailash",
                "latitude": 28.541878,
                "longitude": 77.238455,
                "interchange_lines": []
            },
            {
                "name": "Nehru Enclave",
                "latitude": 28.546058,
                "longitude": 77.251506,
                "interchange_lines": []
            },
            {
                "name": "Kalkaji Mandir",
                "latitude": 28.5494,
                "longitude": 77.2606,
                "interchange_lines": [
                    "Violet"
                ]
            },
            {
                "name": "Okhla NSIC",
                "latitude": 28.554483,
                "longitude": 77.264849,
                "interchange_lines": []
            },
            {
                "name": "Sukhdev Vihar",
                "latitude": 28.559748,
                "longitude": 77.2749,
                "interchange_lines": []
            },
            {
                "name": "Jamia Millia Islamia",
                "latitude": 28.55849,
                "longitude": 77.281165,
                "interchange_lines": []
            },
            {
                "name": "Okhla Vihar",
                "latitude": 28.5613,
                "longitude": 77.29193,
                "interchange_lines": []
            },
            {
                "name": "Jasola Vihar Shaheen Bagh",
                "latitude": 28.545828,
                "longitude": 77.296658,
                "interchange_lines": []
            },
            {
                "name": "Kalindi Kunj",
                "latitude": 28.545219,
                "longitude": 77.305989,
                "interchange_lines": []
            },
            {
                "name": "Okhla Bird Sanctuary",
                "latitude": 28.552942,
                "longitude": 77.321595,
                "interchange_lines": []
            },
            {
                "name": "Botanical Garden",
                "latitude": 28.5641,
                "longitude": 77.3342,
                "interchange_lines": [
                    "Blue"
                ]
            }
        ]
    },
    {
        "line_code": "8A",
        "line_name": "Magenta-North",
        "display_name": "Magenta Line (Deepali Chowk – Majlis Park)",
        "color": "#DB2777",
        "operator": "DMRC",
        "frequency_min": "6–8 min",
        "official_length_km": 9.9,
        "stations": [
            {
                "name": "Deepali Chowk",
                "latitude": 28.69916,
                "longitude": 77.12198,
                "interchange_lines": []
            },
            {
                "name": "Madhuban Chowk",
                "latitude": 28.706,
                "longitude": 77.1287,
                "interchange_lines": []
            },
            {
                "name": "Utsav Chowk",
                "latitude": 28.73838,
                "longitude": 77.13985,
                "interchange_lines": []
            },
            {
                "name": "Haiderpur Badli Mor",
                "latitude": 28.730121,
                "longitude": 77.149403,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "Bhalswa",
                "latitude": 28.7299,
                "longitude": 77.1672,
                "interchange_lines": []
            },
            {
                "name": "Majlis Park",
                "latitude": 28.724431,
                "longitude": 77.181964,
                "interchange_lines": [
                    "Pink",
                    "Pink-North"
                ]
            }
        ]
    },
    {
        "line_code": "9",
        "line_name": "Grey",
        "display_name": "Grey Line",
        "color": "#64748B",
        "operator": "DMRC",
        "frequency_min": "8–10 min",
        "official_length_km": 5.4,
        "stations": [
            {
                "name": "Dwarka",
                "latitude": 28.61564,
                "longitude": 77.02197,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Nangli",
                "latitude": 28.6173,
                "longitude": 77.010437,
                "interchange_lines": []
            },
            {
                "name": "Najafgarh",
                "latitude": 28.612304,
                "longitude": 76.982391,
                "interchange_lines": []
            },
            {
                "name": "Dhansa Bus Stand",
                "latitude": 28.61177,
                "longitude": 76.97761,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "AE",
        "line_name": "Airport Express",
        "display_name": "Airport Express (Orange Line)",
        "color": "#F97316",
        "operator": "DMRC",
        "frequency_min": "10–15 min",
        "official_length_km": 24.9,
        "stations": [
            {
                "name": "New Delhi",
                "latitude": 28.6431,
                "longitude": 77.2223,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "Shivaji Stadium",
                "latitude": 28.62901,
                "longitude": 77.2119,
                "interchange_lines": []
            },
            {
                "name": "Dhaula Kuan",
                "latitude": 28.59178,
                "longitude": 77.16155,
                "interchange_lines": []
            },
            {
                "name": "Delhi Aerocity",
                "latitude": 28.54881,
                "longitude": 77.12092,
                "interchange_lines": []
            },
            {
                "name": "IGI Airport (T-3)",
                "latitude": 28.55693,
                "longitude": 77.08669,
                "interchange_lines": []
            },
            {
                "name": "Dwarka Sector 21",
                "latitude": 28.55226,
                "longitude": 77.05828,
                "interchange_lines": [
                    "Blue"
                ]
            },
            {
                "name": "Yashobhoomi Dwarka Sector 25",
                "latitude": 28.5444,
                "longitude": 77.0264,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "AQ",
        "line_name": "Aqua",
        "display_name": "Aqua Line (Noida Metro)",
        "color": "#06B6D4",
        "operator": "NMRC",
        "frequency_min": "7–10 min",
        "official_length_km": 29.4,
        "stations": [
            {
                "name": "Noida Sector 51",
                "latitude": 28.58569,
                "longitude": 77.3753,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 50",
                "latitude": 28.5751,
                "longitude": 77.378,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 76",
                "latitude": 28.568746,
                "longitude": 77.382685,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 101",
                "latitude": 28.556402,
                "longitude": 77.384798,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 81",
                "latitude": 28.5491,
                "longitude": 77.3901,
                "interchange_lines": []
            },
            {
                "name": "NSEZ",
                "latitude": 28.53262,
                "longitude": 77.39476,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 83",
                "latitude": 28.524115,
                "longitude": 77.397244,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 137",
                "latitude": 28.509079,
                "longitude": 77.409015,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 142",
                "latitude": 28.49943,
                "longitude": 77.41252,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 143",
                "latitude": 28.502663,
                "longitude": 77.426256,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 144",
                "latitude": 28.4986,
                "longitude": 77.4353,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 145",
                "latitude": 28.4826,
                "longitude": 77.4398,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 146",
                "latitude": 28.4688,
                "longitude": 77.4551,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 147",
                "latitude": 28.4593,
                "longitude": 77.4662,
                "interchange_lines": []
            },
            {
                "name": "Noida Sector 148",
                "latitude": 28.448,
                "longitude": 77.4765,
                "interchange_lines": []
            },
            {
                "name": "Knowledge Park II",
                "latitude": 28.456867,
                "longitude": 77.500054,
                "interchange_lines": []
            },
            {
                "name": "Pari Chowk",
                "latitude": 28.463128,
                "longitude": 77.508099,
                "interchange_lines": []
            },
            {
                "name": "Alpha 1",
                "latitude": 28.4709,
                "longitude": 77.5127,
                "interchange_lines": []
            },
            {
                "name": "Delta 1 Greater Noida",
                "latitude": 28.4783,
                "longitude": 77.5252,
                "interchange_lines": []
            },
            {
                "name": "GNIDA Office",
                "latitude": 28.48469,
                "longitude": 77.53635,
                "interchange_lines": []
            },
            {
                "name": "Depot Station",
                "latitude": 28.488848,
                "longitude": 77.54381,
                "interchange_lines": []
            }
        ]
    },
    {
        "line_code": "RM",
        "line_name": "Rapid Metro",
        "display_name": "Rapid Metro Gurugram",
        "color": "#0EA5E9",
        "operator": "DMRC / RMGL",
        "frequency_min": "4–6 min",
        "official_length_km": 12.1,
        "stations": [
            {
                "name": "Sector 55-56",
                "latitude": 28.4232,
                "longitude": 77.1052,
                "interchange_lines": []
            },
            {
                "name": "Sector 54 Chowk",
                "latitude": 28.43285,
                "longitude": 77.10498,
                "interchange_lines": []
            },
            {
                "name": "Sector 53-54",
                "latitude": 28.44655,
                "longitude": 77.10043,
                "interchange_lines": []
            },
            {
                "name": "Sector 42-43",
                "latitude": 28.4575,
                "longitude": 77.0968,
                "interchange_lines": []
            },
            {
                "name": "DLF Phase 1",
                "latitude": 28.4699,
                "longitude": 77.0925,
                "interchange_lines": []
            },
            {
                "name": "Sikanderpur",
                "latitude": 28.482,
                "longitude": 77.0932,
                "interchange_lines": [
                    "Yellow"
                ]
            },
            {
                "name": "DLF Phase 2",
                "latitude": 28.4877,
                "longitude": 77.0931,
                "interchange_lines": []
            },
            {
                "name": "Belvedere Towers",
                "latitude": 28.491669,
                "longitude": 77.088329,
                "interchange_lines": []
            },
            {
                "name": "Cyber City",
                "latitude": 28.4967,
                "longitude": 77.0903,
                "interchange_lines": []
            },
            {
                "name": "Moulsari Avenue",
                "latitude": 28.500841,
                "longitude": 77.094631,
                "interchange_lines": []
            },
            {
                "name": "DLF Phase 3",
                "latitude": 28.49369,
                "longitude": 77.09346,
                "interchange_lines": []
            }
        ]
    }
]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
    )
    return r * (2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)))


@lru_cache(maxsize=1)
def _lines_by_name() -> Dict[str, Dict[str, Any]]:
    return {item["line_name"]: item for item in METRO_LINES_DATA}


@lru_cache(maxsize=1)
def _bus_stops_index() -> List[Tuple[str, float, float, List[str]]]:
    """Load curated DTC bus corridor stops for instant nearby-bus tagging without heavy GTFS startup."""
    from backend.app.services.bus_route_catalog import CURATED_DTC_ROUTES

    stop_routes: Dict[Tuple[str, float, float], set] = {}
    for route_no, info in CURATED_DTC_ROUTES.items():
        for stop in info["stops"]:
            key = (stop["name"], float(stop["latitude"]), float(stop["longitude"]))
            stop_routes.setdefault(key, set()).add(route_no)
    return [(name, lat, lon, sorted(routes)) for (name, lat, lon), routes in stop_routes.items()]


def _nearby_bus_routes(lat: float, lon: float) -> List[str]:
    matched = set()
    for _, slat, slon, routes in _bus_stops_index():
        if _haversine_km(lat, lon, slat, slon) <= 0.45:
            matched.update(routes)
    return sorted(matched)


def get_seed_metro_stations() -> List[Dict[str, Any]]:
    """Return flat station list formatted for TransitStation seeding with exact reciprocal interchanges."""
    records: List[Dict[str, Any]] = []
    for line in METRO_LINES_DATA:
        line_name = line["line_name"]
        color = line["color"]
        for order, station in enumerate(line["stations"], start=1):
            interchanges = station.get("interchange_lines") or []
            records.append(
                {
                    "name": station["name"],
                    "line": line_name,
                    "color": color,
                    "lat": station["latitude"],
                    "lon": station["longitude"],
                    "order": order,
                    "interchange": bool(interchanges),
                    "interchange_lines": ",".join(interchanges),
                }
            )
    return records


def _fares_for_line(line_name: str) -> Dict[str, str]:
    if line_name == "Airport Express":
        return {
            "standard_slabs": "₹10 – ₹70 (Airport Express distance slabs)",
            "smart_card": "10% discount with DMRC Smart Card / NCMC",
            "off_peak": "High-speed 130 km/h express link to IGI Airport T-3 & Yashobhoomi",
            "pass_note": "Tourist Card & QR ticketing supported",
        }
    if line_name == "Rapid Metro":
        return {
            "standard_slabs": "₹20 flat fare across Gurugram Rapid Metro",
            "smart_card": "₹18 with DMRC / Rapid Metro Smart Card",
            "off_peak": "Seamless paid-area / concourse interchange at Sikanderpur",
            "pass_note": "Unified NCMC / DMRC Smart Card accepted",
        }
    if line_name == "Aqua":
        return {
            "standard_slabs": "₹10 (1 stn) · ₹15–₹40 · ₹50 max (Noida–Greater Noida)",
            "smart_card": "10% discount on NMRC Smart Card / SBI City1 Card",
            "off_peak": "Walkway transfer to Blue Line at Noida Sector 51 ↔ Sector 52",
            "pass_note": "NMRC QR & Smart Card ticketing",
        }
    return {
        "standard_slabs": "₹11 (0–2km) · ₹21 (2–5km) · ₹32 (5–12km) · ₹43 (12–21km) · ₹54 (21–32km) · ₹64 (>32km)",
        "smart_card": "10% instant discount on every ride with DMRC Smart Card / NCMC",
        "off_peak": "Extra 10% off-peak discount (before 8am, 12–5pm, after 9pm)",
        "pass_note": "Single-journey QR & Tourist Cards (1-day / 3-day unlimited)",
    }


def list_metro_lines(query: Optional[str] = None) -> List[Dict[str, Any]]:
    """List or search Delhi NCR Metro lines by line name, code, operator, or station name."""
    q = (query or "").strip().lower()
    results: List[Dict[str, Any]] = []
    for line in METRO_LINES_DATA:
        stations = line["stations"]
        if q:
            haystack = " ".join(
                [
                    line["line_code"],
                    line["line_name"],
                    line["display_name"],
                    line["operator"],
                    *[s["name"] for s in stations],
                    *[il for s in stations for il in (s.get("interchange_lines") or [])],
                ]
            ).lower()
            if q not in haystack:
                continue

        matched_stations = [
            s["name"] for s in stations if q and q in s["name"].lower()
        ] if q else []

        interchange_count = sum(
            1
            for s in stations
            if s.get("interchange_lines") or (line["line_name"], s["name"]) in WALKWAY_INTERCHANGES
        )
        results.append(
            {
                "line_code": line["line_code"],
                "line_name": line["line_name"],
                "display_name": line["display_name"],
                "corridor_label": f"{stations[0]['name']} ↔ {stations[-1]['name']}",
                "color": line["color"],
                "operator": line["operator"],
                "frequency_min": line["frequency_min"],
                "station_count": len(stations),
                "origin": stations[0]["name"],
                "destination": stations[-1]["name"],
                "interchange_count": interchange_count,
                "total_distance_km": line["official_length_km"],
                "matched_stations": matched_stations[:4],
                "stations_preview": [s["name"] for s in stations[:5]],
            }
        )
    return results


def get_metro_line_detail(line_identifier: str) -> Optional[Dict[str, Any]]:
    """Return ordered stations, line polyline, fares, and interchanges for a Metro line."""
    key = line_identifier.strip().lower()
    by_name = _lines_by_name()
    target = None
    for line in METRO_LINES_DATA:
        if line["line_name"].lower() == key or line["line_code"].lower() == key or line["display_name"].lower() == key:
            target = line
            break
    if target is None:
        return None

    stations = target["stations"]
    dist_km = target["official_length_km"]
    # Average metro speed ~33 km/h + ~0.5 min dwell per station
    speed_kmh = 55.0 if target["line_name"] == "Airport Express" else 33.0
    est_min = max(8, round((dist_km / speed_kmh) * 60.0 + len(stations) * 0.45))

    formatted_stations = []
    for idx, s in enumerate(stations):
        interchanges = []
        for other_line in s.get("interchange_lines") or []:
            meta = by_name.get(other_line)
            if meta:
                interchanges.append(
                    {
                        "line_name": meta["line_name"],
                        "line_code": meta["line_code"],
                        "display_name": meta["display_name"],
                        "color": meta["color"],
                    }
                )
        walkways = WALKWAY_INTERCHANGES.get((target["line_name"], s["name"]), [])
        formatted_stations.append(
            {
                "sequence": idx + 1,
                "name": s["name"],
                "latitude": s["latitude"],
                "longitude": s["longitude"],
                "interchanges": interchanges,
                "walkway_interchanges": walkways,
                "nearby_bus_routes": _nearby_bus_routes(s["latitude"], s["longitude"]),
                "is_terminal": idx == 0 or idx == len(stations) - 1,
            }
        )

    return {
        "line_code": target["line_code"],
        "line_name": target["line_name"],
        "display_name": target["display_name"],
        "corridor_label": f"{stations[0]['name']} ↔ {stations[-1]['name']}",
        "color": target["color"],
        "operator": target["operator"],
        "frequency_min": target["frequency_min"],
        "total_distance_km": dist_km,
        "estimated_end_to_end_min": est_min,
        "fares": _fares_for_line(target["line_name"]),
        "stations": formatted_stations,
        "polyline_coordinates": [[s["latitude"], s["longitude"]] for s in stations],
    }


@lru_cache(maxsize=1)
def get_metro_network_map() -> Dict[str, Any]:
    """Return the complete Delhi NCR Metro network (all lines & interchange hubs) for interactive map rendering."""
    by_name = _lines_by_name()
    lines_payload = []
    hubs_map: Dict[Tuple[float, float], Dict[str, Any]] = {}

    for line in METRO_LINES_DATA:
        stations = line["stations"]
        lines_payload.append(
            {
                "line_code": line["line_code"],
                "line_name": line["line_name"],
                "display_name": line["display_name"],
                "color": line["color"],
                "operator": line["operator"],
                "station_count": len(stations),
                "total_distance_km": line["official_length_km"],
                "polyline_coordinates": [[s["latitude"], s["longitude"]] for s in stations],
                "stations": [
                    {
                        "name": s["name"],
                        "latitude": s["latitude"],
                        "longitude": s["longitude"],
                        "is_interchange": bool(s.get("interchange_lines")) or (line["line_name"], s["name"]) in WALKWAY_INTERCHANGES,
                        "is_terminal": idx == 0 or idx == len(stations) - 1,
                    }
                    for idx, s in enumerate(stations)
                ],
            }
        )
        for s in stations:
            coord_key = (round(s["latitude"], 5), round(s["longitude"], 5))
            if s.get("interchange_lines") or (line["line_name"], s["name"]) in WALKWAY_INTERCHANGES:
                entry = hubs_map.setdefault(
                    coord_key,
                    {
                        "name": s["name"],
                        "latitude": s["latitude"],
                        "longitude": s["longitude"],
                        "lines": [],
                    },
                )
                line_badge = {
                    "line_code": line["line_code"],
                    "line_name": line["line_name"],
                    "display_name": line["display_name"],
                    "color": line["color"],
                }
                if not any(x["line_name"] == line["line_name"] for x in entry["lines"]):
                    entry["lines"].append(line_badge)
                for other_line in s.get("interchange_lines") or []:
                    meta = by_name.get(other_line)
                    if meta and not any(x["line_name"] == meta["line_name"] for x in entry["lines"]):
                        entry["lines"].append(
                            {
                                "line_code": meta["line_code"],
                                "line_name": meta["line_name"],
                                "display_name": meta["display_name"],
                                "color": meta["color"],
                            }
                        )

    return {
        "total_lines": len(lines_payload),
        "total_stations": sum(len(l["stations"]) for l in lines_payload),
        "lines": lines_payload,
        "interchange_hubs": list(hubs_map.values()),
    }
