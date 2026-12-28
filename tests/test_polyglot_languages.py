"""End-to-end tests for Rust, C#, PHP, C, C++, Ruby, Kotlin, Swift, Scala, and Bash parsers."""
from __future__ import annotations

import io
from pathlib import Path
import zipfile

from engine import analyze
from server.github_scanner import extract_zip_safely


def test_rust_csharp_php_cross_stack_blast_radius(tmp_path: Path):
    (tmp_path / ".env").write_text("STRIPE_KEY=sk_live_123\nDB_URL=postgres://localhost/app\n", encoding="utf-8")
    (tmp_path / "schema.sql").write_text(
        "CREATE TABLE users (id INT PRIMARY KEY, email TEXT, full_name TEXT);\n",
        encoding="utf-8",
    )

    # Rust (Actix-web + cross-file mod/use + env + SQL)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "pricing.rs").write_text(
        """
        pub fn compute_fee(amount: i32) -> i32 {
            let mut total = 0;
            for i in 0..amount {
                if i > 2 { total += i * 2; }
            }
            return total;
        }
        """,
        encoding="utf-8",
    )
    (tmp_path / "src" / "handlers.rs").write_text(
        """
        use crate::pricing::compute_fee;
        use std::env;

        #[get("/api/rust/users/{id}")]
        pub async fn get_rust_user(id: i32) -> i32 {
            let _k = env::var("STRIPE_KEY").unwrap();
            let _q = "SELECT id, email FROM users WHERE id = $1";
            return compute_fee(id);
        }
        """,
        encoding="utf-8",
    )

    # C# (ASP.NET Core + EF Core + env + SQL)
    (tmp_path / "dotnet").mkdir()
    (tmp_path / "dotnet" / "UsersController.cs").write_text(
        """
        using Microsoft.AspNetCore.Mvc;
        using System;

        [Route("api/[controller]")]
        public class UsersController {
            [HttpGet("{id}")]
            public string GetProfile(int id) {
                var db = Environment.GetEnvironmentVariable("DB_URL");
                var q = "SELECT email FROM users WHERE id = @id";
                return db + q;
            }
        }

        [Table("invoices")]
        public class Invoice {
            public int Id { get; set; }
            public string TotalCents { get; set; }
        }
        """,
        encoding="utf-8",
    )

    # PHP (Laravel Route + Eloquent + env + SQL + require_once)
    (tmp_path / "php").mkdir()
    (tmp_path / "php" / "helpers.php").write_text(
        "<?php\nfunction format_user($u) { return $u; }\n",
        encoding="utf-8",
    )
    (tmp_path / "php" / "UserController.php").write_text(
        """<?php
        require_once "./helpers.php";
        Route::get("/api/php/users/{id}", [UserController::class, "show"]);

        class UserController {
            protected $table = "users";
            public function show($id) {
                $key = getenv("STRIPE_KEY");
                $sql = "SELECT id, full_name FROM users WHERE id = ?";
                return format_user($sql);
            }
        }
        """,
        encoding="utf-8",
    )

    a = analyze(tmp_path)
    nodes = a.graph.nodes

    # Rust checks
    assert "func:src/handlers.rs::get_rust_user" in nodes
    assert nodes["file:src/handlers.rs"].lang == "rust"
    assert "route:GET /api/rust/users/{}" in nodes
    assert any(
        e.source == "file:src/handlers.rs" and e.target == "file:src/pricing.rs" and e.kind == "imports"
        for e in a.graph.edges
    )
    assert any(
        e.source == "func:src/handlers.rs::get_rust_user"
        and e.target == "func:src/pricing.rs::compute_fee"
        and e.kind == "calls"
        for e in a.graph.edges
    )

    # C# checks
    assert "func:dotnet/UsersController.cs::UsersController.GetProfile" in nodes
    assert "route:GET /api/users/{}" in nodes
    assert "table:invoices" in nodes
    assert "column:invoices.totalcents" in nodes

    # PHP checks
    assert "func:php/UserController.php::UserController.show" in nodes
    assert "route:GET /api/php/users/{}" in nodes
    assert any(
        e.source == "file:php/UserController.php" and e.target == "file:php/helpers.php" and e.kind == "imports"
        for e in a.graph.edges
    )

    # Cross-stack blast radius from env & SQL column hits Rust, C#, and PHP
    stripe_affected = {item["id"] for item in a.impact("env:STRIPE_KEY")["affected"]}
    assert "func:src/handlers.rs::get_rust_user" in stripe_affected
    assert "route:GET /api/rust/users/{}" in stripe_affected
    assert "func:php/UserController.php::UserController.show" in stripe_affected

    email_affected = {item["id"] for item in a.impact("column:users.email")["affected"]}
    assert "func:src/handlers.rs::get_rust_user" in email_affected
    assert "func:dotnet/UsersController.cs::UsersController.GetProfile" in email_affected


def test_c_cpp_ruby_kotlin_swift_scala_bash_polyglot(tmp_path: Path):
    (tmp_path / ".env").write_text("TAX_RATE=0.18\nAPI_URL=https://api.example.com\n", encoding="utf-8")
    (tmp_path / "schema.sql").write_text("CREATE TABLE orders (id INT, price INT);\n", encoding="utf-8")

    # C + header include
    (tmp_path / "pricing.h").write_text("int helper_tax(int x);\n", encoding="utf-8")
    (tmp_path / "pricing.c").write_text(
        """
        #include <stdlib.h>
        #include "pricing.h"
        int helper_tax(int x) {
            const char* rate = getenv("TAX_RATE");
            const char* q = "SELECT price FROM orders";
            return x * 2;
        }
        """,
        encoding="utf-8",
    )
    # C++ class + Crow route
    (tmp_path / "service.cpp").write_text(
        """
        #include "pricing.h"
        #include <cstdlib>
        class OrderEngine {
        public:
            int process(int n) {
                auto rate = std::getenv("TAX_RATE");
                return helper_tax(n);
            }
        };
        """,
        encoding="utf-8",
    )
    # Ruby (Sinatra + ActiveRecord + require_relative)
    (tmp_path / "util.rb").write_text("def fmt_order(x)\n  x\nend\n", encoding="utf-8")
    (tmp_path / "app.rb").write_text(
        """
        require_relative "./util"
        require "sinatra"

        get "/api/ruby/orders/:id" do
          rate = ENV["TAX_RATE"]
          q = "SELECT price FROM orders"
          fmt_order(rate)
        end

        class Order < ApplicationRecord
          self.table_name = "orders"
        end
        """,
        encoding="utf-8",
    )
    # Kotlin (Spring Boot backend + Jetpack Compose frontend)
    (tmp_path / "OrderController.kt").write_text(
        """
        import org.springframework.web.bind.annotation.GetMapping

        @RequestMapping("/api/kt")
        class OrderController {
            @GetMapping("/orders/{id}")
            fun getOrder(id: Int): String {
                val r = System.getenv("TAX_RATE")
                val q = "SELECT price FROM orders"
                return r + q
            }
        }
        """,
        encoding="utf-8",
    )
    (tmp_path / "OrderScreen.kt").write_text(
        """
        import androidx.compose.runtime.Composable

        @Composable
        fun OrderCard() {
            val title = "Orders"
        }
        """,
        encoding="utf-8",
    )
    # Swift (Vapor backend + SwiftUI frontend)
    (tmp_path / "VaporRoutes.swift").write_text(
        """
        import Vapor

        func listOrders() -> String {
            let rate = Environment.get("TAX_RATE")
            let q = "SELECT price FROM orders"
            return q
        }
        app.get("api", "swift", "orders", use: listOrders)
        """,
        encoding="utf-8",
    )
    (tmp_path / "ContentView.swift").write_text(
        """
        import SwiftUI

        struct ContentView {
            func render() -> String { return "hi" }
        }
        """,
        encoding="utf-8",
    )
    # Scala
    (tmp_path / "OrderService.scala").write_text(
        """
        object OrderService {
          def fetchOrders(): String = {
            val rate = sys.env("TAX_RATE")
            val sql = "SELECT price FROM orders"
            return sql
          }
        }
        """,
        encoding="utf-8",
    )
    # Bash (source + external env + curl + SQL)
    (tmp_path / "common.sh").write_text("log_msg() {\n  echo \"$1\"\n}\n", encoding="utf-8")
    (tmp_path / "deploy.sh").write_text(
        """#!/usr/bin/env bash
        source ./common.sh
        sync_orders() {
            log_msg "$API_URL"
            curl -X GET "$API_URL/api/kt/orders/42"
            psql -c "SELECT price FROM orders"
        }
        """,
        encoding="utf-8",
    )

    a = analyze(tmp_path)
    nodes = a.graph.nodes

    # All languages parsed & represented
    parsed_langs = {n.lang for n in nodes.values() if n.kind == "file"}
    assert {"c", "cpp", "ruby", "kotlin", "swift", "scala", "bash"} <= parsed_langs

    # Routes detected across Ruby, Kotlin, Swift
    assert "route:GET /api/ruby/orders/{}" in nodes
    assert "route:GET /api/kt/orders/{}" in nodes
    assert "route:GET /api/swift/orders" in nodes

    # Folder-agnostic UI vs Backend classification for Kotlin Compose & SwiftUI
    assert nodes["file:OrderScreen.kt"].layer == "frontend"
    assert nodes["file:ContentView.swift"].layer == "frontend"
    assert nodes["file:OrderController.kt"].layer == "backend"
    assert nodes["file:VaporRoutes.swift"].layer == "backend"

    # Cross-file import & call resolution (C++ -> C via header, Bash -> common.sh, Ruby -> util.rb)
    assert any(e.source == "file:service.cpp" and e.target == "file:pricing.c" and e.kind == "imports" for e in a.graph.edges)
    assert any(e.source == "file:deploy.sh" and e.target == "file:common.sh" and e.kind == "imports" for e in a.graph.edges)
    assert any(e.source == "file:app.rb" and e.target == "file:util.rb" and e.kind == "imports" for e in a.graph.edges)

    # Env blast radius spans C, C++, Ruby, Kotlin, Swift, Scala
    tax_affected = {item["id"] for item in a.impact("env:TAX_RATE")["affected"]}
    assert "func:pricing.c::helper_tax" in tax_affected
    assert "func:service.cpp::OrderEngine.process" in tax_affected
    assert "func:OrderController.kt::OrderController.getOrder" in tax_affected
    assert "func:VaporRoutes.swift::listOrders" in tax_affected
    assert "func:OrderService.scala::OrderService.fetchOrders" in tax_affected

    # Bash curl connects to Kotlin route!
    kt_route_affected = {item["id"] for item in a.impact("route:GET /api/kt/orders/{}")["affected"]}
    assert "func:deploy.sh::sync_orders" in kt_route_affected


def test_cross_language_twins_syntax_errors_ignore_and_zip(tmp_path: Path):
    # Same business logic written in Python, Rust, C#, and C++ -> cross-language structural twins!
    (tmp_path / "calc.py").write_text(
        """
def calc_discount(items, limit):
    total = 0
    for item in items:
        if item <= 0:
            continue
        total += item * 2
    discount = 0
    if total > limit:
        discount = total * 10
    return total - discount
""",
        encoding="utf-8",
    )
    (tmp_path / "calc.rs").write_text(
        """
pub fn rust_discount(items: Vec<i32>, limit: i32) -> i32 {
    let mut total = 0;
    for item in items {
        if item <= 0 {
            continue;
        }
        total += item * 2;
    }
    let mut discount = 0;
    if total > limit {
        discount = total * 10;
    }
    return total - discount;
}
""",
        encoding="utf-8",
    )
    (tmp_path / "Calc.cs").write_text(
        """
public class Calc {
    public int CSharpDiscount(int[] items, int limit) {
        int total = 0;
        foreach (var item in items) {
            if (item <= 0) {
                continue;
            }
            total += item * 2;
        }
        int discount = 0;
        if (total > limit) {
            discount = total * 10;
        }
        return total - discount;
    }

    // jfu:ignore intentionally duplicated
    public int IgnoredCopy(int[] items, int limit) {
        int total = 0;
        foreach (var item in items) {
            if (item <= 0) {
                continue;
            }
            total += item * 2;
        }
        int discount = 0;
        if (total > limit) {
            discount = total * 10;
        }
        return total - discount;
    }
}
""",
        encoding="utf-8",
    )
    # Deliberate syntax error in a Rust file -> surfaced for live Code Editor diagnostics
    (tmp_path / "broken.rs").write_text("pub fn oops( {\n    let x = ;\n}\n", encoding="utf-8")

    a = analyze(tmp_path)
    clone_pairs = {(c.a, c.b): c.kind for c in a.graph.clones}
    clone_pairs.update({(c.b, c.a): c.kind for c in a.graph.clones})

    py_id = "func:calc.py::calc_discount"
    rs_id = "func:calc.rs::rust_discount"
    cs_id = "func:Calc.cs::Calc.CSharpDiscount"
    ignored_id = "func:Calc.cs::Calc.IgnoredCopy"

    assert clone_pairs.get((py_id, rs_id)) == "cross-language"
    assert clone_pairs.get((py_id, cs_id)) == "cross-language"
    assert clone_pairs.get((rs_id, cs_id)) == "cross-language"
    # jfu:ignore suppresses clone detection for IgnoredCopy
    assert all(ignored_id not in (c.a, c.b) for c in a.graph.clones)

    # Syntax errors recorded in file node meta
    broken_meta = a.graph.nodes["file:broken.rs"].meta
    assert a.facts["broken.rs"].has_syntax_error is True
    assert len(broken_meta.get("syntax_errors", [])) >= 1

    # ZIP extractor accepts all new extensions (including .dart and .razor)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for fname in (
            "proj/a.rs", "proj/b.cs", "proj/b.razor", "proj/c.php", "proj/d.c", "proj/e.cpp",
            "proj/f.rb", "proj/g.kt", "proj/h.swift", "proj/i.scala", "proj/j.sh", "proj/k.dart",
        ):
            zf.writestr(fname, "// sample\n")
    out_dir = tmp_path / "unzipped"
    assert extract_zip_safely(buf.getvalue(), out_dir) == 12


def test_dart_flutter_and_csharp_blazor_minimal_api(tmp_path: Path):
    (tmp_path / ".env").write_text("DEFAULT_DB=postgres://localhost/shop\nAPI_URL=http://localhost:5000\n", encoding="utf-8")
    (tmp_path / "schema.sql").write_text("CREATE TABLE orders (id INT, total_cents INT);\n", encoding="utf-8")

    # C# Minimal API with MapGroup + GetConnectionString + SQL
    (tmp_path / "Program.cs").write_text(
        """
        using Microsoft.AspNetCore.Builder;

        var api = app.MapGroup("/api/v1");
        api.MapGet("/orders/{id}", GetOrderById);

        string GetOrderById(int id) {
            var conn = config.GetConnectionString("DEFAULT_DB");
            var sql = "SELECT id, total_cents FROM orders WHERE id = @id";
            return conn + sql;
        }
        """,
        encoding="utf-8",
    )

    # C# Blazor `.razor` UI component calling the Minimal API endpoint
    (tmp_path / "OrdersPage.razor").write_text(
        """@page "/orders"
@using Microsoft.AspNetCore.Components

<h1>Orders</h1>

@code {
    private async Task LoadOrder(int id) {
        var order = await Http.GetFromJsonAsync<object>($"/api/v1/orders/{id}");
    }
}
""",
        encoding="utf-8",
    )

    # Flutter UI widget calling the same C# Minimal API endpoint + package: import + env
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "pricing.dart").write_text(
        """
        int dartDiscount(List<int> items, int limit) {
          var total = 0;
          for (var item in items) {
            if (item <= 0) {
              continue;
            }
            total += item * 2;
          }
          var discount = 0;
          if (total > limit) {
            discount = total * 10;
          }
          return total - discount;
        }
        """,
        encoding="utf-8",
    )
    (tmp_path / "lib" / "order_screen.dart").write_text(
        """
        import 'package:flutter/material.dart';
        import 'package:my_app/pricing.dart';

        class OrderScreen extends StatelessWidget {
          Future<void> fetchOrder(int orderId) async {
            const base = String.fromEnvironment("API_URL");
            final res = await dio.get("/api/v1/orders/$orderId");
            final sum = dartDiscount([10, 20], 50);
          }
        }
        """,
        encoding="utf-8",
    )
    # Dart Shelf backend + Drift table
    (tmp_path / "server_dart.dart").write_text(
        """
        import 'package:shelf/shelf.dart';
        import 'package:drift/drift.dart';

        class Customers extends Table {
          IntColumn get id => integer()();
          TextColumn get email => text()();
        }

        void mount(Router router) {
          router.get("/api/dart/health", healthCheck);
        }

        String healthCheck() {
          final db = Platform.environment["DEFAULT_DB"];
          return db ?? "";
        }
        """,
        encoding="utf-8",
    )
    # Python twin to verify Dart <-> Python cross-language structural clone detection
    (tmp_path / "pricing.py").write_text(
        """
def py_discount(items, limit):
    total = 0
    for item in items:
        if item <= 0:
            continue
        total += item * 2
    discount = 0
    if total > limit:
        discount = total * 10
    return total - discount
""",
        encoding="utf-8",
    )

    a = analyze(tmp_path)
    nodes = a.graph.nodes

    # C# Minimal API MapGroup route resolved to `/api/v1/orders/{}`
    assert "route:GET /api/v1/orders/{}" in nodes
    assert "route:GET /api/dart/health" in nodes
    assert "table:customers" in nodes
    assert "column:customers.email" in nodes

    # Folder-agnostic stack inference: Flutter & Blazor -> frontend; Shelf & Minimal API -> backend
    assert nodes["file:lib/order_screen.dart"].layer == "frontend"
    assert nodes["file:OrdersPage.razor"].layer == "frontend"
    assert nodes["file:Program.cs"].layer == "backend"
    assert nodes["file:server_dart.dart"].layer == "backend"

    # Dart `package:my_app/pricing.dart` import & call resolved
    assert any(
        e.source == "file:lib/order_screen.dart" and e.target == "file:lib/pricing.dart" and e.kind == "imports"
        for e in a.graph.edges
    )

    # Full cross-stack blast radius: SQL `orders.total_cents` -> C# Minimal API -> Blazor `.razor` AND Flutter `.dart`!
    col_affected = {item["id"] for item in a.impact("column:orders.total_cents")["affected"]}
    assert "func:Program.cs::GetOrderById" in col_affected
    assert "route:GET /api/v1/orders/{}" in col_affected
    assert "func:OrdersPage.razor::OrdersPage.LoadOrder" in col_affected
    assert "func:lib/order_screen.dart::OrderScreen.fetchOrder" in col_affected

    # Env blast radius hits C# GetConnectionString and Dart Platform.environment
    env_affected = {item["id"] for item in a.impact("env:DEFAULT_DB")["affected"]}
    assert "func:Program.cs::GetOrderById" in env_affected
    assert "func:server_dart.dart::healthCheck" in env_affected

    # Cross-language twin: Dart <-> Python
    clone_pairs = {(c.a, c.b): c.kind for c in a.graph.clones}
    clone_pairs.update({(c.b, c.a): c.kind for c in a.graph.clones})
    assert clone_pairs.get(("func:lib/pricing.dart::dartDiscount", "func:pricing.py::py_discount")) == "cross-language"
