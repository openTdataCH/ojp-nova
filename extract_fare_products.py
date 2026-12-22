"""One-off utility that extracts NOVA fare products from the Stammdaten XML dump.

Reads nova_stammdaten.xml from the XML log directory and writes the resulting
product number -> product name mapping to out.py, which serves as the basis for fare_products.py.
"""
import os
import xml.etree.ElementTree as ET

from configuration import XML_LOG_DIR

current_directory = os.getcwd()
# Parse the XML file
tree = ET.parse(os.path.join(current_directory, XML_LOG_DIR, 'nova_stammdaten.xml'))
root = tree.getroot()

# Initialize the dictionary
products = {}

# Extract the desired information
for product_info in root.findall('.//{http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten}produktInfo'):
    product_nummer = product_info.attrib['{http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten}produktNummer']
    bez = product_info.find('{http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten}produktBezeichnung')
    if bez is None:
        print(product_nummer)
        # Add the extracted data to the dictionary
        products[product_nummer] = product_nummer

    else:
        product_bezeichnung = bez.attrib['{http://nova.voev.ch/services/v14/base}defaultWert']
        # Add the extracted data to the dictionary
        products[product_nummer] = product_bezeichnung

# Generate the out.py file
with open(os.path.join(current_directory, XML_LOG_DIR, 'out.py'), 'w', encoding='utf-8') as f:
    f.write(f'products = {products}\n')
