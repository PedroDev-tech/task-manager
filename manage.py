#!/usr/bin/env python3
"""Administrative tasks for the single-account Task Manager installation."""

import argparse
import getpass
import os
import sys


def read_password(prompt, minimum_length):
    password = getpass.getpass(prompt)
    confirmation = getpass.getpass("Confirme a senha: ")
    if len(password) < minimum_length:
        print(f"A senha deve ter pelo menos {minimum_length} caracteres.", file=sys.stderr)
        return None
    if password != confirmation:
        print("As senhas não coincidem.", file=sys.stderr)
        return None
    return password


def build_parser():
    parser = argparse.ArgumentParser(description="Administração do Task Manager")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser(
        "init-admin",
        help="cria a única conta administrativa (a senha é solicitada com segurança)",
    )
    init.add_argument("--username", help="usuário ou e-mail da conta administrativa")

    commands.add_parser(
        "change-password",
        help="altera a senha da conta existente (a senha é solicitada com segurança)",
    )
    return parser


def main():
    if not os.environ.get("SECRET_KEY", "").strip():
        print(
            "Defina SECRET_KEY no ambiente antes de executar este comando.",
            file=sys.stderr,
        )
        return 2

    args = build_parser().parse_args()

    from app import MIN_PASSWORD_LENGTH, User, app, db, ensure_schema
    from werkzeug.security import generate_password_hash

    with app.app_context():
        ensure_schema()
        users = User.query.order_by(User.id.asc()).all()

        if args.command == "init-admin":
            if users:
                print(
                    "A conta administrativa já está configurada. "
                    "Use 'change-password' para alterar a senha.",
                    file=sys.stderr,
                )
                return 1
            username = (args.username or input("Usuário ou e-mail administrativo: ")).strip()
            if not username or len(username) > 80:
                print("Informe um usuário ou e-mail válido.", file=sys.stderr)
                return 2
            password = read_password("Senha administrativa: ", MIN_PASSWORD_LENGTH)
            if password is None:
                return 2
            db.session.add(
                User(username=username, password_hash=generate_password_hash(password))
            )
            db.session.commit()
            print("Conta administrativa criada com sucesso.")
            return 0

        if len(users) != 1:
            print(
                "É necessário haver exatamente uma conta administrativa para alterar a senha.",
                file=sys.stderr,
            )
            return 1
        password = read_password("Nova senha administrativa: ", MIN_PASSWORD_LENGTH)
        if password is None:
            return 2
        users[0].password_hash = generate_password_hash(password)
        db.session.commit()
        print("Senha administrativa alterada com sucesso.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
