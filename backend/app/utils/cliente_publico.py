"""OB-14: campos de ``clientes`` que podem sair nas respostas HTTP.

Lista de permitidos: qualquer outro campo (senha, vínculo Google, recuperação de senha, marcas de
migração ou campos futuros) fica de fora sem precisar ser citado aqui.
"""

CAMPOS_PUBLICOS = ("_id", "usuario", "email", "role", "status", "created_at")
PROJECAO_PUBLICA = {campo: 1 for campo in CAMPOS_PUBLICOS}


def cliente_publico(cliente):
    """Cópia só com os campos permitidos que existem no documento; ``_id`` em texto."""
    publico = {campo: cliente[campo] for campo in CAMPOS_PUBLICOS if campo in cliente}
    publico["_id"] = str(cliente["_id"])
    return publico
