"""
Módulo para el guardado y carga persistente de cuarteles y predios.
Permite a un usuario no programador guardar sus campos con nombre propio
y reutilizarlos sin tener que volver a dibujarlos cada vez.
"""

import os
import json
from typing import Dict, Any, List, Optional

STORAGE_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "saved_fields.json"
)

# Cuarteles de ejemplo precargados para facilitar el inicio inmediato
DEFAULT_FIELDS = {
    "Viña Ejemplo - Cuartel Principal (Chile Central)": {
        "type": "Polygon",
        "coordinates": [[
            [-70.6120, -33.9210],
            [-70.6120, -33.9180],
            [-70.6080, -33.9180],
            [-70.6080, -33.9210],
            [-70.6120, -33.9210]
        ]]
    }
}

def load_saved_fields() -> Dict[str, Any]:
    """Carga los cuarteles guardados desde el archivo JSON local."""
    if not os.path.exists(STORAGE_FILE):
        save_all_fields(DEFAULT_FIELDS)
        return DEFAULT_FIELDS.copy()
    
    try:
        with open(STORAGE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else DEFAULT_FIELDS.copy()
    except Exception:
        return DEFAULT_FIELDS.copy()

def save_all_fields(fields_dict: Dict[str, Any]) -> None:
    """Guarda el diccionario completo de cuarteles en el archivo JSON."""
    os.makedirs(os.path.dirname(STORAGE_FILE), exist_ok=True)
    with open(STORAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(fields_dict, f, ensure_ascii=False, indent=2)

def save_field(name: str, geometry: Dict[str, Any]) -> bool:
    """Guarda o actualiza un cuartel con un nombre específico."""
    fields = load_saved_fields()
    fields[name.strip()] = geometry
    save_all_fields(fields)
    return True

def delete_field(name: str) -> bool:
    """Elimina un cuartel de la lista guardada."""
    fields = load_saved_fields()
    if name in fields:
        del fields[name]
        save_all_fields(fields)
        return True
    return False
