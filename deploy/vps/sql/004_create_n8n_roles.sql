-- ==============================================================================
-- BioPlatform_ — Migração de Segurança RBAC para n8n no PostgreSQL (Porta 54330)
-- Arquivo: deploy/vps/sql/004_create_n8n_roles.sql
-- ==============================================================================
-- AVISO CRÍTICO DE SEGURANÇA:
-- 1. O n8n NUNCA deve receber privilégios de superusuário (biodev_admin).
-- 2. Conexões à porta 54329 (aiops) são ESTRITAMENTE PROIBIDAS.
-- 3. Apenas permissões de SELECT em esquemas/views autorizados são concedidas.
-- ==============================================================================

\set ON_ERROR_STOP on

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ro_n8n_integrator') THEN
        CREATE ROLE ro_n8n_integrator WITH
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            CONNECTION LIMIT 10;
        RAISE NOTICE 'Role ro_n8n_integrator criada com sucesso.';
    ELSE
        RAISE NOTICE 'Role ro_n8n_integrator já existe.';
    END IF;
END $$;

-- Limitar conexões exclusivamente ao banco semântico
REVOKE ALL ON DATABASE bioplatform_semantic FROM ro_n8n_integrator;
GRANT CONNECT ON DATABASE bioplatform_semantic TO ro_n8n_integrator;

-- Permissões estritas no esquema RAG / Integração
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'rag') THEN
        REVOKE ALL ON SCHEMA rag FROM ro_n8n_integrator;
        GRANT USAGE ON SCHEMA rag TO ro_n8n_integrator;

        -- Leitura estrita de tabelas e views autorizadas
        GRANT SELECT ON ALL TABLES IN SCHEMA rag TO ro_n8n_integrator;
        ALTER DEFAULT PRIVILEGES IN SCHEMA rag GRANT SELECT ON TABLES TO ro_n8n_integrator;

        -- Revogação explícita de escrita e modificação estrutural
        REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA rag FROM ro_n8n_integrator;
        REVOKE CREATE ON SCHEMA rag FROM ro_n8n_integrator;

        RAISE NOTICE 'Privilégios de SELECT concedidos a ro_n8n_integrator no schema rag.';
    END IF;
END $$;

-- Revogar qualquer permissão no esquema public
REVOKE ALL ON SCHEMA public FROM ro_n8n_integrator;
