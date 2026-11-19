"""Generate high-resolution architecture and research diagrams for MEMORA academic submission."""

import sys
sys.path.insert(0, ".")

import matplotlib.pyplot as plt
import matplotlib.patches as patches
from pathlib import Path

# Setup high DPI and clean font
plt.rcParams['figure.dpi'] = 300
plt.rcParams['font.sans-serif'] = 'Arial'
plt.rcParams['font.family'] = 'sans-serif'

output_dir = Path("../final_submission/diagrams")
output_dir.mkdir(parents=True, exist_ok=True)

def generate_system_architecture():
    fig, ax = plt.subplots(figsize=(14, 9), facecolor="#F8FAFC")
    ax.set_facecolor("#F8FAFC")
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 9)
    ax.axis("off")

    # Title
    ax.text(7, 8.6, "MEMORA Unified Intelligence Platform – System Architecture", 
            ha="center", va="center", fontsize=16, fontweight="bold", color="#0F172A")

    # Presentation Tier
    p_box = patches.FancyBboxPatch((0.5, 6.8), 13, 1.4, boxstyle="round,pad=0.2",
                                   ec="#94A3B8", fc="#FFFFFF", lw=1.5)
    ax.add_patch(p_box)
    ax.text(0.8, 7.9, "Presentation Tier (React 19 SPA)", fontsize=11, fontweight="bold", color="#1E293B")
    
    comp_ui = [
        ("Ask MEMORA / Stream UI\n(Token-by-Token SSE)", 1.2, 7.0, 3.2, 0.7),
        ("Interactive Knowledge Graph\n(2D Canvas / 3D WebGL)", 5.0, 7.0, 3.8, 0.7),
        ("Tenant Documents & Analytics\n(Volume & Latency Telemetry)", 9.4, 7.0, 3.8, 0.7)
    ]
    for label, x, y, w, h in comp_ui:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#3B82F6", fc="#EFF6FF", lw=1.2)
        ax.add_patch(box)
        ax.text(x + w/2, y + h/2, label, ha="center", va="center", fontsize=8.5, fontweight="semibold", color="#1E40AF")

    # Ingress & Security Boundary
    sec_box = patches.FancyBboxPatch((0.5, 5.0), 13, 1.4, boxstyle="round,pad=0.2",
                                     ec="#94A3B8", fc="#FFFFFF", lw=1.5)
    ax.add_patch(sec_box)
    ax.text(0.8, 6.1, "Ingress, Security & Multi-Tenant Boundaries (Nginx + FastAPI Security Tier)", 
            fontsize=11, fontweight="bold", color="#1E293B")

    comp_sec = [
        ("Nginx Reverse Proxy\n(Unbuffered SSE, Gzip)", 1.2, 5.2, 2.7, 0.7),
        ("HMAC Session Auth\n(Session Version Revocation)", 4.2, 5.2, 2.7, 0.7),
        ("Double-Submit CSRF Guard\n(X-CSRF-Token Matching)", 7.2, 5.2, 2.7, 0.7),
        ("Tenant Isolation Guard\n(assert_company_scope)", 10.2, 5.2, 3.0, 0.7)
    ]
    for label, x, y, w, h in comp_sec:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#10B981", fc="#ECFDF5", lw=1.2)
        ax.add_patch(box)
        ax.text(x + w/2, y + h/2, label, ha="center", va="center", fontsize=8.5, fontweight="semibold", color="#065F46")

    # Retrieval Engine & KG Tier
    ret_box = patches.FancyBboxPatch((0.5, 2.8), 13, 1.8, boxstyle="round,pad=0.2",
                                     ec="#94A3B8", fc="#FFFFFF", lw=1.5)
    ax.add_patch(ret_box)
    ax.text(0.8, 4.3, "Retrieval Engine & Controlled Knowledge Graph Tier", 
            fontsize=11, fontweight="bold", color="#1E293B")

    comp_ret = [
        ("Dense Vector Search\nFAISS IndexFlatIP (384-dim)\n(all-MiniLM-L6-v2)", 1.2, 3.0, 3.4, 1.1),
        ("Lexical Keyword Search\nRank-BM25 Engine\n(Inverted Token Index)", 5.0, 3.0, 3.4, 1.1),
        ("Knowledge Graph Store\nCurated (25 nodes, 33 rels)\nExpanded (1,431 nodes, 1,753 rels)", 8.8, 3.0, 4.4, 1.1)
    ]
    for label, x, y, w, h in comp_ret:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#8B5CF6", fc="#F5F3FF", lw=1.2)
        ax.add_patch(box)
        ax.text(x + w/2, y + h/2, label, ha="center", va="center", fontsize=8.5, fontweight="semibold", color="#5B21B6")

    # Fusion, Synthesis & Storage Tier
    bot_box = patches.FancyBboxPatch((0.5, 0.5), 13, 1.9, boxstyle="round,pad=0.2",
                                     ec="#94A3B8", fc="#FFFFFF", lw=1.5)
    ax.add_patch(bot_box)
    ax.text(0.8, 2.1, "Inference, Verification & Storage Tier", 
            fontsize=11, fontweight="bold", color="#1E293B")

    comp_bot = [
        ("Reciprocal Rank Fusion\n(RRF k=60, w_kg=1.5)", 1.2, 0.7, 2.6, 1.1),
        ("Groq LPU Inference\n(qwen/qwen3.8-27b)\nTTFT < 350ms", 4.1, 0.7, 2.6, 1.1),
        ("Two-Pass Verification\nClaim Grounding & Abstention", 7.0, 0.7, 2.6, 1.1),
        ("Persistent Storage Volumes\n/app/instance (SQLite WAL)\n/app/data, /app/models", 9.9, 0.7, 3.3, 1.1)
    ]
    for label, x, y, w, h in comp_bot:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#F59E0B", fc="#FFFBEB", lw=1.2)
        ax.add_patch(box)
        ax.text(x + w/2, y + h/2, label, ha="center", va="center", fontsize=8.5, fontweight="semibold", color="#92400E")

    # Connective Arrows
    arrow_props = dict(arrowstyle="->", lw=1.5, color="#64748B")
    ax.annotate("", xy=(7.0, 6.8), xytext=(7.0, 6.4), arrowprops=arrow_props)
    ax.annotate("", xy=(7.0, 5.0), xytext=(7.0, 4.6), arrowprops=arrow_props)
    ax.annotate("", xy=(7.0, 2.8), xytext=(7.0, 2.4), arrowprops=arrow_props)

    plt.tight_layout()
    p = output_dir / "01_system_architecture.png"
    plt.savefig(p, bbox_inches="tight")
    plt.close()
    print(f"Generated: {p}")

def generate_dfd():
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10), facecolor="#F8FAFC")
    for ax in (ax1, ax2):
        ax.set_facecolor("#F8FAFC")
        ax.axis("off")

    # Level 0 DFD
    ax1.set_xlim(0, 14)
    ax1.set_ylim(0, 4.5)
    ax1.text(7, 4.0, "Data Flow Diagram – Level 0 (Context Level)", ha="center", va="center", 
             fontsize=14, fontweight="bold", color="#0F172A")

    # Entities and process
    user_box = patches.FancyBboxPatch((0.8, 1.2), 2.8, 1.8, boxstyle="round,pad=0.1", ec="#1E293B", fc="#F1F5F9", lw=1.5)
    ax1.add_patch(user_box)
    ax1.text(2.2, 2.1, "Enterprise User /\nCompany Admin\n(Authenticated)", ha="center", va="center", fontsize=9.5, fontweight="bold")

    sys_box = patches.Circle((7.0, 2.1), 1.3, ec="#2563EB", fc="#EFF6FF", lw=2.0)
    ax1.add_patch(sys_box)
    ax1.text(7.0, 2.1, "0.0\nMEMORA\nPlatform", ha="center", va="center", fontsize=11, fontweight="bold", color="#1E40AF")

    doc_box = patches.FancyBboxPatch((10.4, 1.2), 2.8, 1.8, boxstyle="round,pad=0.1", ec="#1E293B", fc="#F1F5F9", lw=1.5)
    ax1.add_patch(doc_box)
    ax1.text(11.8, 2.1, "External Enterprise\nCorpus / APIs\n(PDF, PRDs, Groq)", ha="center", va="center", fontsize=9.5, fontweight="bold")

    # Level 0 Flows
    ax1.annotate("Natural Language Query / Credentials", xy=(5.7, 2.6), xytext=(3.6, 2.6),
                 arrowprops=dict(arrowstyle="->", lw=1.5, color="#2563EB"), fontsize=8, color="#1E3A8A")
    ax1.annotate("Verified Streamed Answer & Citations", xy=(3.6, 1.6), xytext=(5.7, 1.6),
                 arrowprops=dict(arrowstyle="->", lw=1.5, color="#059669"), fontsize=8, color="#065F46")
    ax1.annotate("Document Ingest & LLM Tokens", xy=(8.3, 2.6), xytext=(10.4, 2.6),
                 arrowprops=dict(arrowstyle="<-", lw=1.5, color="#D97706"), fontsize=8, color="#92400E")
    ax1.annotate("Index Metadata & LLM Prompts", xy=(10.4, 1.6), xytext=(8.3, 1.6),
                 arrowprops=dict(arrowstyle="<-", lw=1.5, color="#7C3AED"), fontsize=8, color="#5B21B6")

    # Level 1 DFD
    ax2.set_xlim(0, 14)
    ax2.set_ylim(0, 5)
    ax2.text(7, 4.6, "Data Flow Diagram – Level 1 (Query & Retrieval Decomposition)", ha="center", va="center", 
             fontsize=14, fontweight="bold", color="#0F172A")

    nodes_l1 = [
        ("1.0 Authenticate &\nAssert Tenant", 1.0, 2.6, 2.2, 1.1),
        ("2.0 Query Parse &\nNormalize", 4.0, 2.6, 2.2, 1.1),
        ("3.0 Hybrid Retrieval\n(Vector+BM25+KG)", 7.0, 2.6, 2.4, 1.1),
        ("4.0 Reciprocal Rank\nFusion (k=60)", 10.2, 2.6, 2.4, 1.1),
        ("5.0 SSE Streaming\nSynthesis (Groq)", 10.2, 0.6, 2.4, 1.1),
        ("6.0 Two-Pass Claim\nVerification", 5.5, 0.6, 2.4, 1.1),
        ("7.0 Return Verified\nResponse & UI", 1.0, 0.6, 2.2, 1.1),
    ]
    for label, x, y, w, h in nodes_l1:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#334155", fc="#FFFFFF", lw=1.2)
        ax2.add_patch(box)
        ax2.text(x + w/2, y + h/2, label, ha="center", va="center", fontsize=8.5, fontweight="semibold")

    # Connect arrows in sequence
    arr = dict(arrowstyle="->", lw=1.3, color="#2563EB")
    ax2.annotate("", xy=(4.0, 3.15), xytext=(3.2, 3.15), arrowprops=arr)
    ax2.annotate("", xy=(7.0, 3.15), xytext=(6.2, 3.15), arrowprops=arr)
    ax2.annotate("", xy=(10.2, 3.15), xytext=(9.4, 3.15), arrowprops=arr)
    ax2.annotate("", xy=(11.4, 1.7), xytext=(11.4, 2.6), arrowprops=arr)
    ax2.annotate("", xy=(7.9, 1.15), xytext=(10.2, 1.15), arrowprops=arr)
    ax2.annotate("", xy=(3.2, 1.15), xytext=(5.5, 1.15), arrowprops=arr)

    plt.tight_layout()
    p = output_dir / "02_data_flow_diagram_level0_level1.png"
    plt.savefig(p, bbox_inches="tight")
    plt.close()
    print(f"Generated: {p}")

def generate_uml_class():
    fig, ax = plt.subplots(figsize=(14, 9), facecolor="#F8FAFC")
    ax.set_facecolor("#F8FAFC")
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 9)
    ax.axis("off")

    ax.text(7, 8.6, "MEMORA Unified Intelligence Platform – UML Class Diagram", 
            ha="center", va="center", fontsize=16, fontweight="bold", color="#0F172A")

    classes = [
        ("Company", 0.6, 5.0, 3.6, 3.0, [
            "+int id [PK]",
            "+string name",
            "+datetime created_at",
            "+list[User] members",
            "+list[Document] documents",
            "----------------------------",
            "+get_active_users()",
            "+get_document_count()"
        ]),
        ("User", 4.8, 5.0, 4.0, 3.0, [
            "+int id [PK]",
            "+int company_id [FK]",
            "+string name, email",
            "+string password_hash",
            "+string role [admin/member]",
            "+int session_version",
            "+bool email_verified",
            "----------------------------",
            "+verify_password(plain)",
            "+increment_session_version()"
        ]),
        ("Document", 9.4, 5.0, 4.0, 3.0, [
            "+int id [PK]",
            "+int company_id [FK]",
            "+int uploaded_by_user_id [FK]",
            "+string filename, file_hash_sha256",
            "+string mime_type",
            "+int file_size_bytes",
            "+string status [INDEXED/FAILED]",
            "+int chunk_count",
            "----------------------------",
            "+extract_and_chunk()"
        ]),
        ("KnowledgeGraphStore", 0.6, 0.8, 5.8, 3.6, [
            "-dict curated_entities, curated_relationships",
            "-dict expanded_entities, expanded_relationships",
            "-nx.DiGraph graph_networkx",
            "------------------------------------------------",
            "+from_config(entities_csv, relationships_csv)",
            "+attach_expanded_graph(entities, relationships)",
            "+list_entities(query, include_expanded, company_id)",
            "+search_relationships(query, include_expanded, company_id)",
            "+get_entity_detail(entity_id, include_expanded)",
            "+get_neighbors(entity_id, depth, include_expanded)"
        ]),
        ("HybridRetriever", 7.0, 0.8, 6.4, 3.6, [
            "-FaissVectorRetriever vector_retriever",
            "-BM25Retriever bm25_retriever",
            "-KnowledgeGraphStore kg_store",
            "-CrossEncoderReranker reranker",
            "-dict chunk_lookup",
            "------------------------------------------------",
            "+search(query, top_k, include_expanded, company_id)",
            "-_fuse_candidates(vector_hits, bm25_hits, graph_links)",
            "+_link_graph_to_documents(verified_facts)"
        ])
    ]

    for title, x, y, w, h, members in classes:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#334155", fc="#FFFFFF", lw=1.5)
        ax.add_patch(box)
        t_box = patches.Rectangle((x, y + h - 0.5), w, 0.5, ec="#334155", fc="#F1F5F9", lw=1.5)
        ax.add_patch(t_box)
        ax.text(x + w/2, y + h - 0.25, f"<<class>>\n{title}", ha="center", va="center", fontsize=9.5, fontweight="bold")
        
        y_text = y + h - 0.7
        for line in members:
            ax.text(x + 0.15, y_text, line, fontsize=8, fontfamily="monospace", color="#0F172A")
            y_text -= 0.33

    # Relationships
    arr = dict(arrowstyle="->", lw=1.5, color="#64748B")
    ax.annotate("1..* owns", xy=(4.8, 6.5), xytext=(4.2, 6.5), arrowprops=arr, fontsize=8)
    ax.annotate("1..* owns", xy=(9.4, 6.5), xytext=(8.8, 6.5), arrowprops=arr, fontsize=8)
    ax.annotate("queries", xy=(6.4, 2.5), xytext=(7.0, 2.5), arrowprops=arr, fontsize=8)

    plt.tight_layout()
    p = output_dir / "03_uml_class_diagram.png"
    plt.savefig(p, bbox_inches="tight")
    plt.close()
    print(f"Generated: {p}")

def generate_er_diagram():
    fig, ax = plt.subplots(figsize=(14, 9), facecolor="#F8FAFC")
    ax.set_facecolor("#F8FAFC")
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 9)
    ax.axis("off")

    ax.text(7, 8.6, "MEMORA Unified Platform – Entity-Relationship (ER) Schema", 
            ha="center", va="center", fontsize=16, fontweight="bold", color="#0F172A")

    tables = [
        ("COMPANY", 0.6, 5.2, 3.4, 2.8, [
            "id: INTEGER [PK]",
            "name: VARCHAR(160)",
            "created_at: DATETIME"
        ]),
        ("USER", 5.0, 5.2, 3.8, 2.8, [
            "id: INTEGER [PK]",
            "company_id: INTEGER [FK -> COMPANY.id]",
            "name: VARCHAR(120)",
            "email: VARCHAR(254) [UNIQUE]",
            "password_hash: VARCHAR(128)",
            "role: VARCHAR(30)",
            "session_version: INTEGER",
            "email_verified: BOOLEAN",
            "created_at: DATETIME"
        ]),
        ("DOCUMENT", 9.8, 5.2, 3.6, 2.8, [
            "id: INTEGER [PK]",
            "company_id: INTEGER [FK -> COMPANY.id]",
            "uploaded_by_user_id: INTEGER [FK]",
            "filename: VARCHAR(255)",
            "file_hash_sha256: VARCHAR(64)",
            "mime_type: VARCHAR(100)",
            "file_size_bytes: INTEGER",
            "status: VARCHAR(30)",
            "chunk_count: INTEGER"
        ]),
        ("QUERY_HISTORY", 1.5, 1.0, 4.8, 3.2, [
            "id: INTEGER [PK]",
            "company_id: INTEGER [FK -> COMPANY.id]",
            "user_id: INTEGER [FK -> USER.id]",
            "query_text: TEXT",
            "answer_text: TEXT",
            "verification_status: VARCHAR(40)",
            "latency_ms: FLOAT",
            "cited_doc_ids: JSON",
            "created_at: DATETIME"
        ]),
        ("DOCUMENT_CHUNK", 7.5, 1.0, 5.0, 3.2, [
            "id: INTEGER [PK]",
            "document_id: INTEGER [FK -> DOCUMENT.id]",
            "company_id: INTEGER [FK -> COMPANY.id]",
            "chunk_id: VARCHAR(64) [INDEX]",
            "chunk_text: TEXT",
            "chunk_index: INTEGER",
            "metadata_json: JSON",
            "created_at: DATETIME"
        ])
    ]

    for title, x, y, w, h, cols in tables:
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1", ec="#334155", fc="#FFFFFF", lw=1.5)
        ax.add_patch(box)
        t_box = patches.Rectangle((x, y + h - 0.45), w, 0.45, ec="#334155", fc="#E2E8F0", lw=1.5)
        ax.add_patch(t_box)
        ax.text(x + w/2, y + h - 0.22, title, ha="center", va="center", fontsize=9.5, fontweight="bold", color="#1E293B")
        
        y_text = y + h - 0.7
        for c in cols:
            bold = "[PK]" in c or "[FK" in c
            col_color = "#1E40AF" if "[PK]" in c else ("#047857" if "[FK" in c else "#334155")
            ax.text(x + 0.15, y_text, c, fontsize=8.5, fontfamily="monospace", fontweight="bold" if bold else "normal", color=col_color)
            y_text -= 0.32

    # Cardinality connectors
    arr = dict(arrowstyle="<|-|>", lw=1.5, color="#64748B")
    ax.annotate("1 : N", xy=(5.0, 6.6), xytext=(4.0, 6.6), arrowprops=arr, fontsize=8)
    ax.annotate("1 : N", xy=(9.8, 6.6), xytext=(8.8, 6.6), arrowprops=arr, fontsize=8)
    ax.annotate("1 : N", xy=(3.8, 4.2), xytext=(2.3, 5.2), arrowprops=arr, fontsize=8)
    ax.annotate("1 : N", xy=(10.0, 4.2), xytext=(11.5, 5.2), arrowprops=arr, fontsize=8)

    plt.tight_layout()
    p = output_dir / "04_entity_relationship_diagram.png"
    plt.savefig(p, bbox_inches="tight")
    plt.close()
    print(f"Generated: {p}")

def generate_latency_breakdown():
    fig, ax = plt.subplots(figsize=(12, 6), facecolor="#F8FAFC")
    ax.set_facecolor("#F8FAFC")

    stages = [
        "Auth & CSRF\nVerification",
        "Hybrid Retrieval\n(FAISS+BM25+KG)",
        "Prompt\nConstruction",
        "Streaming TTFT\n(First Token)",
        "Token Generation\n(Full Stream)",
        "Two-Pass\nVerification",
        "TOTAL END-TO-END\nLIFECYCLE"
    ]
    latencies = [4.2, 75.3, 5.1, 312.4, 2045.0, 738.0, 3180.0]
    colors = ["#10B981", "#3B82F6", "#6366F1", "#EC4899", "#8B5CF6", "#F59E0B", "#EF4444"]

    bars = ax.bar(stages, latencies, color=colors, width=0.55, edgecolor="#1E293B", linewidth=1.2)
    ax.set_ylabel("Latency (Milliseconds)", fontsize=11, fontweight="bold", color="#0F172A")
    ax.set_title("MEMORA /ask/stream Lifecycle Latency Breakdown (Phase 7 Optimization Results)", 
                 fontsize=13, fontweight="bold", color="#0F172A", pad=15)
    ax.grid(axis="y", linestyle="--", alpha=0.5)

    for bar in bars:
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width()/2, h + 60, f"{h:,.1f} ms",
                ha="center", va="bottom", fontsize=8.5, fontweight="bold", color="#1E293B")

    ax.set_ylim(0, 3600)
    plt.tight_layout()
    p = output_dir / "05_latency_breakdown_timeline.png"
    plt.savefig(p, bbox_inches="tight")
    plt.close()
    print(f"Generated: {p}")

def generate_ablation_chart():
    fig, ax = plt.subplots(figsize=(12, 6.5), facecolor="#F8FAFC")
    ax.set_facecolor("#F8FAFC")

    modes = ["FAISS Only", "BM25 Only", "Hybrid (RRF)", "Hybrid + Curated KG", "Hybrid + Expanded KG"]
    mrr = [0.5694, 0.7799, 0.7778, 0.8069, 0.8486]
    p1 = [0.4583, 0.7083, 0.7083, 0.7083, 0.7917]
    r10 = [0.6667, 0.9167, 0.9167, 0.9583, 0.9375]

    import numpy as np
    x = np.arange(len(modes))
    width = 0.25

    rects1 = ax.bar(x - width, mrr, width, label='MRR', color='#2563EB', edgecolor='#1E293B')
    rects2 = ax.bar(x, p1, width, label='Precision@1', color='#10B981', edgecolor='#1E293B')
    rects3 = ax.bar(x + width, r10, width, label='Recall@10', color='#F59E0B', edgecolor='#1E293B')

    ax.set_ylabel('Score (0.0 to 1.0)', fontsize=11, fontweight='bold', color='#0F172A')
    ax.set_title('MEMORA Retrieval Ablation Study: Dense vs. Lexical vs. Hybrid vs. Knowledge Graph',
                 fontsize=13, fontweight='bold', color='#0F172A', pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(modes, fontsize=9.5, fontweight='semibold')
    ax.legend(loc='upper left', frameon=True, facecolor='#FFFFFF')
    ax.grid(axis='y', linestyle='--', alpha=0.5)
    ax.set_ylim(0, 1.1)

    for rects in (rects1, rects2, rects3):
        for bar in rects:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width()/2, h + 0.02, f"{h:.4f}",
                    ha='center', va='bottom', fontsize=7.5, fontweight='bold')

    plt.tight_layout()
    p = output_dir / "07_retrieval_ablation_comparison_chart.png"
    plt.savefig(p, bbox_inches="tight")
    plt.close()
    print(f"Generated: {p}")

def main():
    print("=" * 70)
    print("GENERATING ACADEMIC PUBLICATION-GRADE DIAGRAMS FOR SUBMISSION")
    print("=" * 70)
    generate_system_architecture()
    generate_dfd()
    generate_uml_class()
    generate_er_diagram()
    generate_latency_breakdown()
    generate_ablation_chart()
    print("=" * 70)
    print(f"All 6 diagram assets successfully created in {output_dir.resolve()}")
    print("=" * 70)

if __name__ == "__main__":
    main()
