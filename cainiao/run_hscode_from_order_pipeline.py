from cainiao.extract_goods_brand_from_order_excels import extract_goods_brand_info
from cainiao.hscode.runner import generate_hscode
from cainiao.hscode_audit import report_hscode_audit
from config import DOWNLOADS_DIR

# 结构说明见 cainiao/hscode/__init__.py；海关编码 / 商品类目统一在 cainiao/hscode_config.py 配置
OUTPUT_DIR = r"D:\TB\taofenxiao\海关备案"


def pipeline_jingya():
    lists = {
        "shoe": rf"{OUTPUT_DIR}\shoes.xlsx",
        "barbour": rf"{OUTPUT_DIR}\barbour.xlsx",
        "toast": rf"{OUTPUT_DIR}\toast.xlsx",
    }

    shoes_written, barbour_written, toast_written, audit = extract_goods_brand_info(
        input_dir=str(DOWNLOADS_DIR),
        shoes_output=lists["shoe"],
        barbour_output=lists["barbour"],
        toast_output=lists["toast"],
    )
    written = {"shoe": shoes_written, "barbour": barbour_written, "toast": toast_written}

    generated_ids = set()
    issues = list(audit["issues"])
    for key, input_list in lists.items():
        if not written[key]:
            print(f"[INFO] 本次没有 {key} 订单，跳过。")
            continue
        result = generate_hscode(key, input_list, OUTPUT_DIR, sheet_name="sheet1")
        generated_ids |= result["generated_ids"]
        issues += result["issues"]

    report_hscode_audit(OUTPUT_DIR, audit["order_ids"], generated_ids, issues, audit["ignored_files"])


if __name__ == "__main__":
    pipeline_jingya()
