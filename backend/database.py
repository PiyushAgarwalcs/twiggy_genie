"""
Creates the asynchronous database engine and session.
Where it fits       : database stage.
Used by             : backend modules that query PostgreSQL.
Key rules           : pooled connections check liveness before use.
"""
