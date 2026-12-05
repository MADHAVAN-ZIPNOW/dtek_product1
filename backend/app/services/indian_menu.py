"""A ready-made Indian restaurant menu (South and North Indian, Chinese-Indian, drinks, sweets) for the waiter mode.

Prices are typical mid-range restaurant prices in rupees. They are only a starting point: the owner changes any price in the Excel and uploads it again,
and every bill follows. (category, item, Tamil name, "V" veg / "N" non-veg, price in rupees, details)
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

MENU: list[tuple[str, str, str, str, int, str]] = [
    # ---- Tiffin: South Indian breakfast and evening ----
    ("Tiffin", "Idli (2 pcs)", "இட்லி", "V", 40, "Steamed rice cakes with sambar and chutneys"),
    ("Tiffin", "Mini Idli (14 pcs)", "மினி இட்லி", "V", 70, "Small idlis soaked in hot sambar"),
    ("Tiffin", "Ghee Podi Idli", "நெய் பொடி இட்லி", "V", 80, "Idli tossed in ghee and spicy gun powder"),
    ("Tiffin", "Medu Vada (2 pcs)", "மெது வடை", "V", 50, "Crisp urad dal doughnuts, with sambar and chutney"),
    ("Tiffin", "Sambar Vada", "சாம்பார் வடை", "V", 70, "Medu vada dipped in sambar"),
    ("Tiffin", "Curd Vada (Thayir Vada)", "தயிர் வடை", "V", 75, "Vada soaked in seasoned curd"),
    ("Tiffin", "Plain Dosa", "சாதா தோசை", "V", 60, "Thin crisp rice and lentil crepe"),
    ("Tiffin", "Masala Dosa", "மசாலா தோசை", "V", 90, "Dosa filled with spiced potato"),
    ("Tiffin", "Ghee Roast", "நெய் ரோஸ்ட்", "V", 100, "Extra crisp dosa roasted in ghee"),
    ("Tiffin", "Onion Dosa", "வெங்காய தோசை", "V", 85, "Dosa topped with chopped onions"),
    ("Tiffin", "Rava Dosa", "ரவா தோசை", "V", 90, "Lacy semolina dosa with cashew and pepper"),
    ("Tiffin", "Onion Rava Dosa", "வெங்காய ரவா தோசை", "V", 100, "Rava dosa with onions"),
    ("Tiffin", "Paper Roast", "பேப்பர் ரோஸ்ட்", "V", 110, "Giant paper thin crisp dosa"),
    ("Tiffin", "Set Dosa (3 pcs)", "செட் தோசை", "V", 80, "Soft spongy dosas with sagu"),
    ("Tiffin", "Podi Dosa", "பொடி தோசை", "V", 85, "Dosa spread with spicy gun powder"),
    ("Tiffin", "Cheese Dosa", "சீஸ் தோசை", "V", 110, "Dosa with melted cheese"),
    ("Tiffin", "Paneer Dosa", "பனீர் தோசை", "V", 120, "Dosa filled with spiced paneer"),
    ("Tiffin", "Mysore Masala Dosa", "மைசூர் மசாலா தோசை", "V", 110, "Red chutney spread, potato masala inside"),
    ("Tiffin", "Uttapam", "ஊத்தப்பம்", "V", 80, "Thick rice pancake"),
    ("Tiffin", "Onion Uttapam", "வெங்காய ஊத்தப்பம்", "V", 90, "Uttapam topped with onion and chilli"),
    ("Tiffin", "Tomato Uttapam", "தக்காளி ஊத்தப்பம்", "V", 90, "Uttapam topped with tomato"),
    ("Tiffin", "Pongal", "பொங்கல்", "V", 70, "Rice and moong dal with pepper, cumin and ghee"),
    ("Tiffin", "Pongal Vada Combo", "பொங்கல் வடை", "V", 90, "Ven pongal with one vada"),
    ("Tiffin", "Rava Kichadi", "ரவா கிச்சடி", "V", 60, "Semolina cooked with vegetables"),
    ("Tiffin", "Upma", "உப்புமா", "V", 50, "Semolina with mustard, curry leaves and onion"),
    ("Tiffin", "Poori Masala (2 pcs)", "பூரி மசால்", "V", 70, "Puffed fried bread with potato masala"),
    ("Tiffin", "Chapathi Kurma (2 pcs)", "சப்பாத்தி குருமா", "V", 70, "Soft chapathi with vegetable kurma"),
    ("Tiffin", "Parotta (1 pc)", "பரோட்டா", "V", 25, "Layered flaky flatbread"),
    ("Tiffin", "Veechu Parotta", "வீச்சு பரோட்டா", "V", 30, "Thin stretched parotta"),
    ("Tiffin", "Kothu Parotta (Veg)", "கொத்து பரோட்டா (வெஜ்)", "V", 110, "Shredded parotta stir fried with vegetables"),
    ("Tiffin", "Egg Kothu Parotta", "முட்டை கொத்து பரோட்டா", "N", 130, "Shredded parotta with egg and salna"),
    ("Tiffin", "Chicken Kothu Parotta", "சிக்கன் கொத்து பரோட்டா", "N", 160, "Shredded parotta with chicken and egg"),
    ("Tiffin", "Appam with Stew (2 pcs)", "ஆப்பம்", "V", 90, "Lacy rice hoppers with coconut milk stew"),
    ("Tiffin", "Idiyappam with Kurma (3 pcs)", "இடியாப்பம்", "V", 80, "String hoppers with vegetable kurma"),
    ("Tiffin", "Adai Avial", "அடை அவியல்", "V", 90, "Mixed lentil crepes with avial"),
    ("Tiffin", "Bonda (2 pcs)", "போண்டா", "V", 40, "Potato balls dipped in gram flour batter, fried"),
    ("Tiffin", "Mixed Bajji (plate)", "பஜ்ஜி", "V", 60, "Banana, onion and chilli fritters"),
    ("Tiffin", "Sundal", "சுண்டல்", "V", 40, "Seasoned boiled chickpeas with coconut"),
    ("Tiffin", "Murukku", "முறுக்கு", "V", 30, "Crunchy rice flour spiral snack"),
    # ---- Meals and rice ----
    ("Meals & Rice", "South Indian Meals (unlimited)", "சாப்பாடு", "V", 140, "Rice, sambar, rasam, kootu, poriyal, curd, papad, sweet"),
    ("Meals & Rice", "Mini Meals", "மினி மீல்ஸ்", "V", 100, "Rice, sambar, rasam, one poriyal, curd"),
    ("Meals & Rice", "Special Meals (Veg)", "ஸ்பெஷல் மீல்ஸ்", "V", 160, "Unlimited meals with two vegetables and payasam"),
    ("Meals & Rice", "Banana Leaf Meals", "வாழை இலை சாப்பாடு", "V", 170, "Traditional meals served on a banana leaf"),
    ("Meals & Rice", "Non-Veg Meals (Chicken)", "நான்-வெஜ் மீல்ஸ்", "N", 200, "Meals with chicken curry and fry"),
    ("Meals & Rice", "Fish Meals", "மீன் சாப்பாடு", "N", 220, "Meals with fish curry and fish fry"),
    ("Meals & Rice", "Mutton Meals", "மட்டன் சாப்பாடு", "N", 280, "Meals with mutton curry and chukka"),
    ("Meals & Rice", "Curd Rice", "தயிர் சாதம்", "V", 60, "Rice mixed with curd, tempered with mustard"),
    ("Meals & Rice", "Lemon Rice", "எலுமிச்சை சாதம்", "V", 65, "Rice tossed with lemon, peanuts and curry leaves"),
    ("Meals & Rice", "Tamarind Rice (Puliyodharai)", "புளியோதரை", "V", 70, "Tangy tamarind flavoured rice"),
    ("Meals & Rice", "Tomato Rice", "தக்காளி சாதம்", "V", 70, "Rice cooked with tomato and spices"),
    ("Meals & Rice", "Coconut Rice", "தேங்காய் சாதம்", "V", 70, "Rice with fresh grated coconut"),
    ("Meals & Rice", "Sambar Rice", "சாம்பார் சாதம்", "V", 75, "Rice and sambar cooked together"),
    ("Meals & Rice", "Bisi Bele Bath", "பிசிபேளாபாத்", "V", 90, "Spicy rice, lentils and vegetables with ghee"),
    ("Meals & Rice", "Plain Rice", "சாதம்", "V", 60, "Steamed rice"),
    ("Meals & Rice", "Extra Rice", "கூடுதல் சாதம்", "V", 30, "A second helping of rice"),
    ("Meals & Rice", "Jeera Rice", "சீரக சாதம்", "V", 110, "Basmati rice with cumin"),
    ("Meals & Rice", "Ghee Rice", "நெய் சோறு", "V", 100, "Fragrant rice cooked in ghee"),
    ("Meals & Rice", "Veg Pulao", "வெஜ் புலாவ்", "V", 130, "Mild basmati rice with vegetables"),
    ("Meals & Rice", "Peas Pulao", "பட்டாணி புலாவ்", "V", 130, "Basmati rice with green peas"),
    ("Meals & Rice", "Veg Fried Rice", "வெஜ் ஃப்ரைட் ரைஸ்", "V", 120, "Wok fried rice with vegetables"),
    ("Meals & Rice", "Egg Fried Rice", "முட்டை ஃப்ரைட் ரைஸ்", "N", 130, "Wok fried rice with egg"),
    ("Meals & Rice", "Chicken Fried Rice", "சிக்கன் ஃப்ரைட் ரைஸ்", "N", 160, "Wok fried rice with chicken and egg"),
    ("Meals & Rice", "Schezwan Fried Rice", "ஷெஸ்வான் ஃப்ரைட் ரைஸ்", "V", 150, "Fried rice in spicy Schezwan sauce"),
    ("Meals & Rice", "Sambar (bowl)", "சாம்பார்", "V", 60, "Lentil and vegetable stew"),
    ("Meals & Rice", "Rasam (bowl)", "ரசம்", "V", 50, "Peppery tamarind and tomato soup"),
    # ---- Biryani ----
    ("Biryani", "Veg Biryani", "வெஜ் பிரியாணி", "V", 150, "Basmati rice dum cooked with vegetables"),
    ("Biryani", "Paneer Biryani", "பனீர் பிரியாணி", "V", 190, "Basmati rice layered with spiced paneer"),
    ("Biryani", "Mushroom Biryani", "காளான் பிரியாணி", "V", 180, "Biryani with masala mushrooms"),
    ("Biryani", "Egg Biryani", "முட்டை பிரியாணி", "N", 160, "Biryani with boiled masala eggs"),
    ("Biryani", "Chicken Biryani", "சிக்கன் பிரியாணி", "N", 200, "Seeraga samba rice with chicken"),
    ("Biryani", "Hyderabadi Chicken Dum Biryani", "ஹைதராபாதி சிக்கன் தம் பிரியாணி", "N", 230, "Dum cooked basmati biryani with chicken"),
    ("Biryani", "Chicken 65 Biryani", "சிக்கன் 65 பிரியாணி", "N", 220, "Chicken biryani topped with chicken 65"),
    ("Biryani", "Mutton Biryani", "மட்டன் பிரியாணி", "N", 280, "Biryani with tender mutton pieces"),
    ("Biryani", "Prawn Biryani", "இறால் பிரியாணி", "N", 300, "Biryani with masala prawns"),
    ("Biryani", "Fish Biryani", "மீன் பிரியாணி", "N", 280, "Biryani with fried fish pieces"),
    ("Biryani", "Chicken Biryani Family Pack (4 persons)", "சிக்கன் பிரியாணி குடும்ப பேக்", "N", 750, "Biryani for four with raita and brinjal curry"),
    ("Biryani", "Onion Raita", "வெங்காய ராய்தா", "V", 40, "Whisked curd with onion and cucumber"),
    ("Biryani", "Boondi Raita", "பூந்தி ராய்தா", "V", 45, "Whisked curd with crisp boondi"),
    # ---- Starters: vegetarian ----
    ("Starters Veg", "Gobi 65", "கோபி 65", "V", 140, "Crisp spiced cauliflower fry"),
    ("Starters Veg", "Gobi Manchurian", "காலிஃபிளவர் மஞ்சூரியன்", "V", 140, "Cauliflower in a tangy soy chilli sauce"),
    ("Starters Veg", "Chilli Gobi", "சில்லி கோபி", "V", 150, "Cauliflower tossed with capsicum and green chilli"),
    ("Starters Veg", "Paneer Tikka", "பனீர் டிக்கா", "V", 220, "Paneer marinated in curd and spices, tandoor grilled"),
    ("Starters Veg", "Paneer 65", "பனீர் 65", "V", 200, "Crisp fried paneer in a spicy coating"),
    ("Starters Veg", "Chilli Paneer", "சில்லி பனீர்", "V", 210, "Paneer cubes in chilli soy sauce"),
    ("Starters Veg", "Mushroom 65", "காளான் 65", "V", 180, "Crisp fried spicy mushrooms"),
    ("Starters Veg", "Chilli Mushroom", "சில்லி காளான்", "V", 190, "Mushrooms in chilli soy sauce"),
    ("Starters Veg", "Baby Corn Manchurian", "பேபி கார்ன் மஞ்சூரியன்", "V", 170, "Crisp baby corn in manchurian sauce"),
    ("Starters Veg", "Veg Manchurian (Dry)", "வெஜ் மஞ்சூரியன்", "V", 140, "Vegetable balls in a spicy dry sauce"),
    ("Starters Veg", "Veg Spring Roll (4 pcs)", "வெஜ் ஸ்பிரிங் ரோல்", "V", 120, "Crisp rolls filled with vegetables"),
    ("Starters Veg", "Veg Cutlet (2 pcs)", "வெஜ் கட்லெட்", "V", 90, "Crumb fried vegetable patties"),
    ("Starters Veg", "Hara Bhara Kebab", "ஹரா பரா கபாப்", "V", 170, "Spinach and green pea kebabs"),
    ("Starters Veg", "French Fries", "ஃப்ரெஞ்ச் ஃப்ரைஸ்", "V", 100, "Salted potato fries"),
    ("Starters Veg", "Onion Pakoda", "வெங்காய பக்கோடா", "V", 80, "Crunchy onion fritters"),
    ("Starters Veg", "Mixed Veg Pakoda", "கலவை பக்கோடா", "V", 90, "Assorted vegetable fritters"),
    ("Starters Veg", "Samosa (2 pcs)", "சமோசா", "V", 40, "Pastry filled with spiced potato and peas"),
    # ---- Starters: non-vegetarian ----
    ("Starters Non-Veg", "Chicken 65", "சிக்கன் 65", "N", 180, "Spicy deep fried chicken, curry leaf and chilli"),
    ("Starters Non-Veg", "Chicken Lollipop (6 pcs)", "சிக்கன் லாலிபாப்", "N", 200, "Fried chicken winglets in spicy sauce"),
    ("Starters Non-Veg", "Chilli Chicken", "சில்லி சிக்கன்", "N", 190, "Chicken, capsicum and onion in chilli sauce"),
    ("Starters Non-Veg", "Chicken Manchurian", "சிக்கன் மஞ்சூரியன்", "N", 190, "Chicken balls in a tangy soy sauce"),
    ("Starters Non-Veg", "Pepper Chicken (Dry)", "பெப்பர் சிக்கன்", "N", 200, "Chicken stir fried with crushed black pepper"),
    ("Starters Non-Veg", "Chicken Pakoda", "சிக்கன் பக்கோடா", "N", 180, "Crisp fried chicken pieces in gram flour"),
    ("Starters Non-Veg", "Country Chicken Fry (Nattu Kozhi)", "நாட்டு கோழி வறுவல்", "N", 260, "Country chicken roasted with pepper and spices"),
    ("Starters Non-Veg", "Chicken Tikka", "சிக்கன் டிக்கா", "N", 240, "Boneless chicken grilled in tandoor"),
    ("Starters Non-Veg", "Chicken Malai Tikka", "சிக்கன் மலாய் டிக்கா", "N", 260, "Creamy marinated chicken tikka"),
    ("Starters Non-Veg", "Chicken Hariyali Tikka", "சிக்கன் ஹரியாலி டிக்கா", "N", 250, "Green herb marinated chicken tikka"),
    ("Starters Non-Veg", "Chicken Seekh Kebab", "சிக்கன் சீக் கபாப்", "N", 250, "Minced chicken skewers"),
    ("Starters Non-Veg", "Tandoori Chicken (Half)", "தந்தூரி சிக்கன் (அரை)", "N", 260, "Half chicken roasted in tandoor"),
    ("Starters Non-Veg", "Tandoori Chicken (Full)", "தந்தூரி சிக்கன் (முழு)", "N", 480, "Whole chicken roasted in tandoor"),
    ("Starters Non-Veg", "Mutton Seekh Kebab", "மட்டன் சீக் கபாப்", "N", 320, "Minced mutton skewers"),
    ("Starters Non-Veg", "Mutton Chukka", "மட்டன் சுக்கா", "N", 320, "Dry roasted mutton with pepper and onion"),
    ("Starters Non-Veg", "Mutton Pepper Fry", "மட்டன் பெப்பர் ஃப்ரை", "N", 330, "Mutton with black pepper, roasted dry"),
    ("Starters Non-Veg", "Fish Finger", "ஃபிஷ் ஃபிங்கர்", "N", 260, "Crumb fried fish strips"),
    ("Starters Non-Veg", "Fish Fry (Vanjaram)", "வஞ்சிரம் மீன் வறுவல்", "N", 320, "Seer fish steak marinated and fried"),
    ("Starters Non-Veg", "Apollo Fish", "அப்போலோ ஃபிஷ்", "N", 280, "Crisp fish in a tangy chilli sauce"),
    ("Starters Non-Veg", "Prawn Fry", "இறால் வறுவல்", "N", 300, "Prawns marinated in masala and fried"),
    ("Starters Non-Veg", "Prawn 65", "இறால் 65", "N", 290, "Spicy crisp fried prawns"),
    ("Starters Non-Veg", "Omelette", "ஆம்லெட்", "N", 50, "Two egg omelette with onion and chilli"),
    ("Starters Non-Veg", "Egg Podimas", "முட்டை பொடிமாஸ்", "N", 90, "Scrambled egg with onion and curry leaves"),
    ("Starters Non-Veg", "Half Boil", "பாதி வேகவைத்த முட்டை", "N", 30, "Egg with a soft yolk and pepper"),
    ("Starters Non-Veg", "Boiled Egg", "அவித்த முட்டை", "N", 15, "Hard boiled egg"),
    # ---- Curries: vegetarian ----
    ("Curries Veg", "Paneer Butter Masala", "பனீர் பட்டர் மசாலா", "V", 220, "Paneer in a creamy tomato butter gravy"),
    ("Curries Veg", "Kadai Paneer", "கடாய் பனீர்", "V", 220, "Paneer with capsicum and freshly ground spices"),
    ("Curries Veg", "Palak Paneer", "பாலக் பனீர்", "V", 210, "Paneer in a spinach gravy"),
    ("Curries Veg", "Paneer Tikka Masala", "பனீர் டிக்கா மசாலா", "V", 230, "Grilled paneer in a spiced onion tomato gravy"),
    ("Curries Veg", "Shahi Paneer", "ஷாஹி பனீர்", "V", 230, "Paneer in a rich cashew cream gravy"),
    ("Curries Veg", "Matar Paneer", "மட்டர் பனீர்", "V", 210, "Paneer and green peas in gravy"),
    ("Curries Veg", "Dal Tadka", "தால் தட்கா", "V", 150, "Yellow lentils tempered with garlic and cumin"),
    ("Curries Veg", "Dal Fry", "தால் ஃப்ரை", "V", 140, "Lentils with onion, tomato and spices"),
    ("Curries Veg", "Dal Makhani", "தால் மக்கானி", "V", 180, "Slow cooked black lentils with butter and cream"),
    ("Curries Veg", "Chana Masala", "சன்னா மசாலா", "V", 150, "Chickpeas in a spicy onion tomato gravy"),
    ("Curries Veg", "Aloo Gobi", "ஆலு கோபி", "V", 150, "Potato and cauliflower dry curry"),
    ("Curries Veg", "Jeera Aloo", "ஜீரா ஆலு", "V", 130, "Potatoes tossed with cumin"),
    ("Curries Veg", "Mix Veg Curry", "கலவை காய்கறி கறி", "V", 160, "Seasonal vegetables in gravy"),
    ("Curries Veg", "Veg Kolhapuri", "வெஜ் கோல்ஹாபுரி", "V", 170, "Spicy mixed vegetable curry"),
    ("Curries Veg", "Malai Kofta", "மலாய் கோஃப்தா", "V", 200, "Paneer potato dumplings in cream gravy"),
    ("Curries Veg", "Bhindi Masala", "வெண்டைக்காய் மசாலா", "V", 150, "Okra cooked with onion and spices"),
    ("Curries Veg", "Baingan Bharta", "கத்தரிக்காய் பர்தா", "V", 160, "Smoked and mashed brinjal curry"),
    ("Curries Veg", "Mushroom Masala", "காளான் மசாலா", "V", 180, "Mushrooms in onion tomato masala"),
    ("Curries Veg", "Veg Kurma", "வெஜ் குருமா", "V", 130, "Vegetables in a coconut based gravy"),
    ("Curries Veg", "Channa Dal Kootu", "கடலை பருப்பு கூட்டு", "V", 110, "Chana dal with vegetables and coconut"),
    # ---- Curries: non-vegetarian ----
    ("Curries Non-Veg", "Butter Chicken", "பட்டர் சிக்கன்", "N", 260, "Tandoori chicken in a creamy tomato butter gravy"),
    ("Curries Non-Veg", "Chicken Tikka Masala", "சிக்கன் டிக்கா மசாலா", "N", 270, "Grilled chicken in a spiced onion tomato gravy"),
    ("Curries Non-Veg", "Kadai Chicken", "கடாய் சிக்கன்", "N", 250, "Chicken with capsicum and ground spices"),
    ("Curries Non-Veg", "Chicken Chettinad", "செட்டிநாடு சிக்கன்", "N", 250, "Fiery Chettinad style chicken curry"),
    ("Curries Non-Veg", "Chicken Curry (Home Style)", "சிக்கன் குழம்பு", "N", 220, "Traditional South Indian chicken gravy"),
    ("Curries Non-Veg", "Pepper Chicken Gravy", "பெப்பர் சிக்கன் கிரேவி", "N", 240, "Chicken in a black pepper gravy"),
    ("Curries Non-Veg", "Chicken Korma", "சிக்கன் குருமா", "N", 250, "Chicken in a mild coconut and nut gravy"),
    ("Curries Non-Veg", "Nattu Kozhi Kuzhambu", "நாட்டுக்கோழி குழம்பு", "N", 280, "Country chicken curry in ground spices"),
    ("Curries Non-Veg", "Mutton Rogan Josh", "மட்டன் ரோகன் ஜோஷ்", "N", 340, "Kashmiri style mutton curry"),
    ("Curries Non-Veg", "Mutton Curry", "மட்டன் குழம்பு", "N", 320, "South Indian mutton gravy"),
    ("Curries Non-Veg", "Mutton Chettinad", "மட்டன் செட்டிநாடு", "N", 340, "Spicy Chettinad mutton curry"),
    ("Curries Non-Veg", "Egg Curry", "முட்டை குழம்பு", "N", 120, "Boiled eggs in a spicy gravy"),
    ("Curries Non-Veg", "Egg Masala", "முட்டை மசாலா", "N", 130, "Eggs in a thick onion tomato masala"),
    ("Curries Non-Veg", "Fish Curry", "மீன் குழம்பு", "N", 260, "Tangy tamarind based fish curry"),
    ("Curries Non-Veg", "Fish Masala", "மீன் மசாலா", "N", 270, "Fish pieces in thick masala"),
    ("Curries Non-Veg", "Prawn Masala", "இறால் மசாலா", "N", 300, "Prawns cooked in onion tomato masala"),
    # ---- Breads ----
    ("Breads", "Chapathi (1 pc)", "சப்பாத்தி", "V", 20, "Soft wheat flatbread"),
    ("Breads", "Phulka (1 pc)", "புல்கா", "V", 15, "Puffed light wheat bread"),
    ("Breads", "Poori (1 pc)", "பூரி", "V", 25, "Deep fried puffed bread"),
    ("Breads", "Tandoori Roti", "தந்தூரி ரொட்டி", "V", 25, "Wheat bread baked in tandoor"),
    ("Breads", "Butter Roti", "பட்டர் ரொட்டி", "V", 30, "Tandoori roti brushed with butter"),
    ("Breads", "Plain Naan", "நான்", "V", 40, "Soft refined flour bread from the tandoor"),
    ("Breads", "Butter Naan", "பட்டர் நான்", "V", 50, "Naan brushed with butter"),
    ("Breads", "Garlic Naan", "பூண்டு நான்", "V", 60, "Naan topped with garlic and coriander"),
    ("Breads", "Cheese Naan", "சீஸ் நான்", "V", 80, "Naan stuffed with cheese"),
    ("Breads", "Kulcha (Plain)", "குல்சா", "V", 50, "Soft leavened bread"),
    ("Breads", "Aloo Kulcha", "ஆலு குல்சா", "V", 70, "Kulcha stuffed with spiced potato"),
    ("Breads", "Paneer Kulcha", "பனீர் குல்சா", "V", 90, "Kulcha stuffed with paneer"),
    ("Breads", "Lachha Paratha", "லச்சா பராத்தா", "V", 50, "Layered crisp wheat paratha"),
    ("Breads", "Aloo Paratha", "ஆலு பராத்தா", "V", 70, "Paratha stuffed with spiced potato"),
    ("Breads", "Rumali Roti", "ரூமாலி ரொட்டி", "V", 40, "Paper thin handkerchief bread"),
    # ---- Chinese and soups ----
    ("Chinese & Soups", "Veg Noodles", "வெஜ் நூடுல்ஸ்", "V", 120, "Wok tossed noodles with vegetables"),
    ("Chinese & Soups", "Hakka Noodles", "ஹக்கா நூடுல்ஸ்", "V", 140, "Thin noodles with cabbage, carrot and spring onion"),
    ("Chinese & Soups", "Schezwan Noodles", "ஷெஸ்வான் நூடுல்ஸ்", "V", 150, "Noodles in spicy Schezwan sauce"),
    ("Chinese & Soups", "Egg Noodles", "முட்டை நூடுல்ஸ்", "N", 130, "Noodles tossed with scrambled egg"),
    ("Chinese & Soups", "Chicken Noodles", "சிக்கன் நூடுல்ஸ்", "N", 160, "Noodles with chicken and egg"),
    ("Chinese & Soups", "Manchow Soup (Veg)", "மஞ்சவ் சூப்", "V", 90, "Spicy vegetable soup with crispy noodles"),
    ("Chinese & Soups", "Hot and Sour Soup (Veg)", "ஹாட் அண்ட் சவர் சூப்", "V", 90, "Peppery tangy vegetable soup"),
    ("Chinese & Soups", "Sweet Corn Soup (Veg)", "ஸ்வீட் கார்ன் சூப்", "V", 90, "Creamy sweet corn soup"),
    ("Chinese & Soups", "Tomato Soup", "தக்காளி சூப்", "V", 80, "Smooth tomato soup with croutons"),
    ("Chinese & Soups", "Veg Clear Soup", "வெஜ் சூப்", "V", 70, "Light vegetable broth"),
    ("Chinese & Soups", "Chicken Clear Soup", "சிக்கன் சூப்", "N", 110, "Light chicken broth with pepper"),
    ("Chinese & Soups", "Mutton Paya Soup", "ஆட்டுக்கால் சூப்", "N", 140, "Slow cooked goat trotters soup"),
    # ---- Chaat, rolls, sandwiches and burgers ----
    ("Chaat & Snacks", "Pav Bhaji (2 pav)", "பாவ் பாஜி", "V", 110, "Mashed spiced vegetables with buttered pav"),
    ("Chaat & Snacks", "Vada Pav", "வடா பாவ்", "V", 50, "Potato fritter in a soft bun"),
    ("Chaat & Snacks", "Pani Puri (6 pcs)", "பானி பூரி", "V", 50, "Crisp puris with spiced mint water"),
    ("Chaat & Snacks", "Bhel Puri", "பேல் பூரி", "V", 60, "Puffed rice, sev, onion and chutneys"),
    ("Chaat & Snacks", "Sev Puri", "சேவ் பூரி", "V", 60, "Flat puris topped with potato, sev and chutney"),
    ("Chaat & Snacks", "Dahi Puri", "தயிர் பூரி", "V", 70, "Puris filled with curd, sev and sweet chutney"),
    ("Chaat & Snacks", "Masala Puri", "மசாலா பூரி", "V", 60, "Crushed puris in spicy peas gravy"),
    ("Chaat & Snacks", "Corn Chaat", "கார்ன் சாட்", "V", 70, "Sweet corn with lemon, chilli and chaat masala"),
    ("Chaat & Snacks", "Veg Sandwich", "வெஜ் சாண்ட்விச்", "V", 80, "Toasted bread with vegetables and chutney"),
    ("Chaat & Snacks", "Grilled Cheese Sandwich", "கிரில்டு சீஸ் சாண்ட்விச்", "V", 100, "Grilled sandwich with melted cheese"),
    ("Chaat & Snacks", "Veg Burger", "வெஜ் பர்கர்", "V", 100, "Vegetable patty burger with salad"),
    ("Chaat & Snacks", "Chicken Burger", "சிக்கன் பர்கர்", "N", 140, "Crisp chicken patty burger with salad"),
    ("Chaat & Snacks", "Veg Roll", "வெஜ் ரோல்", "V", 80, "Paratha wrap with vegetables"),
    ("Chaat & Snacks", "Paneer Roll", "பனீர் ரோல்", "V", 110, "Paratha wrap with spiced paneer"),
    ("Chaat & Snacks", "Egg Roll", "முட்டை ரோல்", "N", 90, "Paratha wrap with egg and onion"),
    ("Chaat & Snacks", "Chicken Roll", "சிக்கன் ரோல்", "N", 120, "Paratha wrap with chicken"),
    # ---- Sides ----
    ("Sides", "Papad (roasted)", "அப்பளம்", "V", 15, "Roasted lentil wafer"),
    ("Sides", "Masala Papad", "மசாலா அப்பளம்", "V", 40, "Papad topped with onion, tomato and spices"),
    ("Sides", "Curd (bowl)", "தயிர்", "V", 30, "Fresh set curd"),
    ("Sides", "Pickle", "ஊறுகாய்", "V", 10, "Mango or lime pickle"),
    ("Sides", "Green Salad", "சாலட்", "V", 60, "Cucumber, onion, tomato and carrot"),
    # ---- Desserts ----
    ("Desserts", "Gulab Jamun (2 pcs)", "குலாப் ஜாமூன்", "V", 60, "Soft milk dumplings in sugar syrup"),
    ("Desserts", "Rasmalai (2 pcs)", "ரசமலாய்", "V", 90, "Soft cheese patties in saffron milk"),
    ("Desserts", "Rasgulla (2 pcs)", "ரசகுல்லா", "V", 60, "Spongy cheese balls in syrup"),
    ("Desserts", "Kesari", "கேசரி", "V", 40, "Semolina sweet with ghee and cashew"),
    ("Desserts", "Payasam", "பாயசம்", "V", 50, "Sweet milk pudding with vermicelli or rice"),
    ("Desserts", "Wheat Halwa", "கோதுமை அல்வா", "V", 60, "Soft ghee halwa"),
    ("Desserts", "Gajar Halwa", "கேரட் அல்வா", "V", 90, "Carrot cooked in milk and ghee"),
    ("Desserts", "Vanilla Ice Cream (scoop)", "வெனிலா ஐஸ்கிரீம்", "V", 50, "A scoop of vanilla ice cream"),
    ("Desserts", "Chocolate Ice Cream (scoop)", "சாக்லேட் ஐஸ்கிரீம்", "V", 60, "A scoop of chocolate ice cream"),
    ("Desserts", "Butterscotch Ice Cream (scoop)", "பட்டர்ஸ்காட்ச் ஐஸ்கிரீம்", "V", 60, "A scoop of butterscotch ice cream"),
    ("Desserts", "Kulfi", "குல்ஃபி", "V", 70, "Dense cardamom and pistachio ice"),
    ("Desserts", "Falooda", "ஃபலூடா", "V", 130, "Rose milk, vermicelli, basil seeds and ice cream"),
    ("Desserts", "Jigarthanda", "ஜிகர்தண்டா", "V", 90, "Madurai cold drink with milk, almond gum and ice cream"),
    ("Desserts", "Fruit Salad with Ice Cream", "பழ சாலட் ஐஸ்கிரீம்", "V", 120, "Fresh fruits with a scoop of ice cream"),
    ("Desserts", "Sizzling Brownie with Ice Cream", "பிரவுனி ஐஸ்கிரீம்", "V", 160, "Hot chocolate brownie with ice cream"),
    # ---- Hot drinks ----
    ("Hot Drinks", "Tea", "டீ", "V", 15, "Milk tea"),
    ("Hot Drinks", "Masala Tea", "மசாலா டீ", "V", 25, "Tea with ginger and cardamom"),
    ("Hot Drinks", "Black Tea", "பிளாக் டீ", "V", 15, "Tea without milk"),
    ("Hot Drinks", "Lemon Tea", "லெமன் டீ", "V", 20, "Black tea with lemon"),
    ("Hot Drinks", "Filter Coffee", "ஃபில்டர் காபி", "V", 25, "South Indian decoction coffee with milk"),
    ("Hot Drinks", "Hot Milk", "பால்", "V", 25, "A cup of hot milk"),
    ("Hot Drinks", "Badam Milk", "பாதாம் பால்", "V", 50, "Hot milk with almond and saffron"),
    ("Hot Drinks", "Horlicks / Boost", "ஹார்லிக்ஸ் / பூஸ்ட்", "V", 40, "Malted milk drink"),
    # ---- Cold drinks and juices ----
    ("Cold Drinks", "Buttermilk", "மோர்", "V", 25, "Spiced churned curd drink"),
    ("Cold Drinks", "Masala Buttermilk", "மசாலா மோர்", "V", 30, "Buttermilk with ginger, chilli and curry leaves"),
    ("Cold Drinks", "Sweet Lassi", "லஸ்ஸி", "V", 60, "Sweet thick curd drink"),
    ("Cold Drinks", "Salt Lassi", "உப்பு லஸ்ஸி", "V", 50, "Salted curd drink with cumin"),
    ("Cold Drinks", "Mango Lassi", "மாம்பழ லஸ்ஸி", "V", 80, "Curd drink blended with mango"),
    ("Cold Drinks", "Fresh Lime Juice", "எலுமிச்சை சாறு", "V", 40, "Fresh lime, sweet or salt"),
    ("Cold Drinks", "Fresh Lime Soda", "லைம் சோடா", "V", 50, "Lime with soda, sweet or salt"),
    ("Cold Drinks", "Jaljeera", "ஜல்ஜீரா", "V", 40, "Spiced cumin and mint cooler"),
    ("Cold Drinks", "Rose Milk", "ரோஸ் மில்க்", "V", 50, "Chilled milk with rose syrup"),
    ("Cold Drinks", "Tender Coconut", "இளநீர்", "V", 50, "Fresh tender coconut water"),
    ("Cold Drinks", "Mineral Water (1 litre)", "குடிநீர் பாட்டில்", "V", 20, "Packaged drinking water"),
    ("Cold Drinks", "Soft Drink (300 ml)", "குளிர்பானம்", "V", 30, "Cola, lemon or orange"),
    ("Cold Drinks", "Soda", "சோடா", "V", 25, "Plain soda"),
    ("Cold Drinks", "Orange Juice", "ஆரஞ்சு ஜூஸ்", "V", 70, "Fresh orange juice"),
    ("Cold Drinks", "Watermelon Juice", "தர்பூசணி ஜூஸ்", "V", 60, "Fresh watermelon juice"),
    ("Cold Drinks", "Pineapple Juice", "அன்னாசி ஜூஸ்", "V", 70, "Fresh pineapple juice"),
    ("Cold Drinks", "Mosambi Juice", "சாத்துக்குடி ஜூஸ்", "V", 70, "Fresh sweet lime juice"),
    ("Cold Drinks", "Apple Juice", "ஆப்பிள் ஜூஸ்", "V", 80, "Fresh apple juice"),
    ("Cold Drinks", "Mango Juice", "மாம்பழ ஜூஸ்", "V", 80, "Fresh mango juice"),
    ("Cold Drinks", "Banana Milkshake", "வாழைப்பழ மில்க்ஷேக்", "V", 80, "Banana blended with chilled milk"),
    ("Cold Drinks", "Chocolate Milkshake", "சாக்லேட் மில்க்ஷேக்", "V", 90, "Chocolate blended with chilled milk"),
    ("Cold Drinks", "Cold Coffee", "கோல்ட் காபி", "V", 80, "Chilled coffee with milk"),
    ("Cold Drinks", "Cold Coffee with Ice Cream", "கோல்ட் காபி ஐஸ்கிரீம்", "V", 100, "Cold coffee topped with ice cream"),
    # ---- Combos and charges ----
    ("Combos", "Veg Thali", "வெஜ் தாலி", "V", 180, "Two curries, dal, rice, roti, curd, papad and sweet"),
    ("Combos", "North Indian Thali", "நார்த் இந்தியன் தாலி", "V", 220, "Paneer, dal, vegetable, rice, naan, raita and sweet"),
    ("Combos", "Kids Meal", "குழந்தைகள் உணவு", "V", 120, "Small rice, curd, one vegetable and a sweet"),
    ("Combos", "Chicken Biryani + Soft Drink", "சிக்கன் பிரியாணி + குளிர்பானம்", "N", 230, "Chicken biryani with a soft drink"),
    ("Combos", "Veg Meals + Buttermilk", "வெஜ் மீல்ஸ் + மோர்", "V", 160, "Unlimited meals with buttermilk"),
    ("Combos", "Packing Charge (per box)", "பார்சல் கட்டணம்", "V", 10, "Takeaway container"),
]

CATEGORY_COLOURS = {
    "Tiffin": "FFF4D6", "Meals & Rice": "E8F5E9", "Biryani": "FFE9D6", "Starters Veg": "E3F2FD", "Starters Non-Veg": "FDE7E7", "Curries Veg": "EDF7E1",
    "Curries Non-Veg": "FBE3EA", "Breads": "F5EDE3", "Chinese & Soups": "E7EEF9", "Chaat & Snacks": "FFF0E0", "Sides": "F1F1F1", "Desserts": "F6E8FB",
    "Hot Drinks": "EFE6DD", "Cold Drinks": "E0F4F7", "Combos": "EAEAFB",
}
HEAD = ["Item", "Price (₹)", "Tamil name", "Category", "Veg / Non-veg", "Details"]
WIDTHS = (38, 11, 34, 18, 14, 62)


def build_xlsx() -> bytes:
    """The menu as an Excel file: edit any price, add or remove rows, then upload it in the app (Orders, Setup, Menu and prices)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Menu"
    ws.append(HEAD)
    thin = Side(style="thin", color="D9DEE8")
    for cat, name, tamil, veg, price, details in MENU:
        ws.append([name, price, tamil, cat, "Veg" if veg == "V" else "Non-veg", details])
        row = ws[ws.max_row]
        fill = PatternFill("solid", fgColor=CATEGORY_COLOURS.get(cat, "FFFFFF"))
        for c in row:
            c.fill, c.border, c.alignment = fill, Border(bottom=thin), Alignment(vertical="center", wrap_text=(c.column == 6))
            c.font = Font(name="Nirmala UI", size=11)
        row[1].number_format = '"₹" #,##0.00'
        row[1].font = Font(name="Nirmala UI", size=11, bold=True)
        row[4].font = Font(name="Nirmala UI", size=11, color="1B7F3B" if veg == "V" else "B3261E", bold=True)
    for c in ws[1]:
        c.font, c.fill = Font(name="Nirmala UI", bold=True, color="FFFFFF", size=12), PatternFill("solid", fgColor="0078D4")
        c.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 24
    for i, w in enumerate(WIDTHS, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:F{ws.max_row}"
    help_ws = wb.create_sheet("How to use")
    lines = [
        ("Talkwise menu: how to use this file", True),
        ("", False),
        ("1. Change any price in the Price column. Keep the column headers in the first row of the Menu sheet.", False),
        ("2. Add your own dishes at the bottom (Item and Price are needed). Delete dishes you do not serve.", False),
        ("3. Tamil name (optional): the waiter can say the dish in Tamil or English and it is understood.", False),
        ("4. Save the file, then in the Talkwise app open Orders, Setup, Menu and prices, and tap Upload.", False),
        ("5. Every bill and every open table follows the new prices at once.", False),
        ("", False),
        ("Prices here are typical restaurant prices in rupees, only a starting point. GST is added on the bill from the Restaurant details in the app.", False),
        (f"Dishes in this file: {len(MENU)}", False),
    ]
    for text, bold in lines:
        help_ws.append([text])
        help_ws.cell(help_ws.max_row, 1).font = Font(name="Nirmala UI", size=14 if bold else 11, bold=bold)
    help_ws.column_dimensions["A"].width = 120
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
