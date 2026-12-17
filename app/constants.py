"""Static reference data: airports, item categories, prohibited items."""

# IATA code -> (city, airport name, country). Extend freely.
AIRPORTS = {
    # India
    "DEL": ("Delhi", "Indira Gandhi Intl", "India"),
    "BOM": ("Mumbai", "Chhatrapati Shivaji Maharaj Intl", "India"),
    "BLR": ("Bengaluru", "Kempegowda Intl", "India"),
    "HYD": ("Hyderabad", "Rajiv Gandhi Intl", "India"),
    "MAA": ("Chennai", "Chennai Intl", "India"),
    "CCU": ("Kolkata", "Netaji Subhas Chandra Bose Intl", "India"),
    "COK": ("Kochi", "Cochin Intl", "India"),
    "AMD": ("Ahmedabad", "Sardar Vallabhbhai Patel Intl", "India"),
    "PNQ": ("Pune", "Pune", "India"),
    "GOI": ("Goa", "Dabolim", "India"),
    "GOX": ("Goa", "Manohar Intl (Mopa)", "India"),
    "JAI": ("Jaipur", "Jaipur Intl", "India"),
    "LKO": ("Lucknow", "Chaudhary Charan Singh Intl", "India"),
    "TRV": ("Thiruvananthapuram", "Trivandrum Intl", "India"),
    "ATQ": ("Amritsar", "Sri Guru Ram Dass Jee Intl", "India"),
    "IXC": ("Chandigarh", "Chandigarh Intl", "India"),
    "CCJ": ("Kozhikode", "Calicut Intl", "India"),
    "GAU": ("Guwahati", "Lokpriya Gopinath Bordoloi Intl", "India"),
    "BBI": ("Bhubaneswar", "Biju Patnaik Intl", "India"),
    "PAT": ("Patna", "Jay Prakash Narayan", "India"),
    "IDR": ("Indore", "Devi Ahilya Bai Holkar", "India"),
    "NAG": ("Nagpur", "Dr. Babasaheb Ambedkar Intl", "India"),
    "VNS": ("Varanasi", "Lal Bahadur Shastri Intl", "India"),
    "SXR": ("Srinagar", "Sheikh ul-Alam Intl", "India"),
    "IXB": ("Bagdogra", "Bagdogra", "India"),
    "CJB": ("Coimbatore", "Coimbatore Intl", "India"),
    "IXE": ("Mangaluru", "Mangaluru Intl", "India"),
    "VTZ": ("Visakhapatnam", "Visakhapatnam", "India"),
    # Middle East
    "DXB": ("Dubai", "Dubai Intl", "UAE"),
    "AUH": ("Abu Dhabi", "Zayed Intl", "UAE"),
    "SHJ": ("Sharjah", "Sharjah Intl", "UAE"),
    "DOH": ("Doha", "Hamad Intl", "Qatar"),
    "MCT": ("Muscat", "Muscat Intl", "Oman"),
    "BAH": ("Bahrain", "Bahrain Intl", "Bahrain"),
    "KWI": ("Kuwait City", "Kuwait Intl", "Kuwait"),
    "RUH": ("Riyadh", "King Khalid Intl", "Saudi Arabia"),
    "JED": ("Jeddah", "King Abdulaziz Intl", "Saudi Arabia"),
    "DMM": ("Dammam", "King Fahd Intl", "Saudi Arabia"),
    # Asia-Pacific
    "SIN": ("Singapore", "Changi", "Singapore"),
    "KUL": ("Kuala Lumpur", "Kuala Lumpur Intl", "Malaysia"),
    "BKK": ("Bangkok", "Suvarnabhumi", "Thailand"),
    "HKG": ("Hong Kong", "Hong Kong Intl", "Hong Kong"),
    "NRT": ("Tokyo", "Narita Intl", "Japan"),
    "HND": ("Tokyo", "Haneda", "Japan"),
    "ICN": ("Seoul", "Incheon Intl", "South Korea"),
    "PEK": ("Beijing", "Capital Intl", "China"),
    "PVG": ("Shanghai", "Pudong Intl", "China"),
    "CMB": ("Colombo", "Bandaranaike Intl", "Sri Lanka"),
    "KTM": ("Kathmandu", "Tribhuvan Intl", "Nepal"),
    "DAC": ("Dhaka", "Hazrat Shahjalal Intl", "Bangladesh"),
    "SYD": ("Sydney", "Kingsford Smith", "Australia"),
    "MEL": ("Melbourne", "Melbourne", "Australia"),
    "PER": ("Perth", "Perth", "Australia"),
    "AKL": ("Auckland", "Auckland", "New Zealand"),
    # Europe
    "LHR": ("London", "Heathrow", "UK"),
    "LGW": ("London", "Gatwick", "UK"),
    "MAN": ("Manchester", "Manchester", "UK"),
    "BHX": ("Birmingham", "Birmingham", "UK"),
    "CDG": ("Paris", "Charles de Gaulle", "France"),
    "FRA": ("Frankfurt", "Frankfurt", "Germany"),
    "MUC": ("Munich", "Munich", "Germany"),
    "AMS": ("Amsterdam", "Schiphol", "Netherlands"),
    "ZRH": ("Zurich", "Zurich", "Switzerland"),
    "MAD": ("Madrid", "Barajas", "Spain"),
    "FCO": ("Rome", "Fiumicino", "Italy"),
    "IST": ("Istanbul", "Istanbul", "Turkey"),
    "DUB": ("Dublin", "Dublin", "Ireland"),
    # Americas
    "JFK": ("New York", "John F. Kennedy Intl", "USA"),
    "EWR": ("Newark", "Newark Liberty Intl", "USA"),
    "ORD": ("Chicago", "O'Hare Intl", "USA"),
    "SFO": ("San Francisco", "San Francisco Intl", "USA"),
    "LAX": ("Los Angeles", "Los Angeles Intl", "USA"),
    "SEA": ("Seattle", "Seattle-Tacoma Intl", "USA"),
    "IAD": ("Washington DC", "Dulles Intl", "USA"),
    "ATL": ("Atlanta", "Hartsfield-Jackson", "USA"),
    "DFW": ("Dallas", "Dallas/Fort Worth Intl", "USA"),
    "IAH": ("Houston", "George Bush Intercontinental", "USA"),
    "BOS": ("Boston", "Logan Intl", "USA"),
    "YYZ": ("Toronto", "Pearson Intl", "Canada"),
    "YVR": ("Vancouver", "Vancouver Intl", "Canada"),
    # Africa
    "JNB": ("Johannesburg", "O. R. Tambo Intl", "South Africa"),
    "NBO": ("Nairobi", "Jomo Kenyatta Intl", "Kenya"),
    "ADD": ("Addis Ababa", "Bole Intl", "Ethiopia"),
}


def airport_label(code):
    a = AIRPORTS.get(code)
    return "%s (%s)" % (a[0], code) if a else code


def city(code):
    a = AIRPORTS.get(code)
    return a[0] if a else code


CATEGORIES = {
    "documents": "Documents & passports",
    "electronics": "Electronics",
    "durables": "Consumer durables",
    "clothing": "Clothing & accessories",
    "medicines": "Medicines (with prescription)",
    "food": "Packaged food",
    "other": "Other",
}

PROHIBITED = [
    "Cash, bearer instruments, or gold/jewellery above customs limits",
    "Drugs, narcotics or any controlled substance",
    "Weapons, ammunition, explosives, fireworks",
    "Flammable or pressurised items (aerosols, lighter fluid, gas cylinders)",
    "Loose lithium batteries / power banks in checked baggage",
    "Perishable meat, plants or seeds without permits",
    "Counterfeit goods, or anything the traveller is not allowed to inspect",
]
