"""v13.19: text that starts with '=' (e.g. '== 아래는 간선 AG 기준 ==') is stored by openpyxl as a formula, and Excel then
says the file is damaged and removes it ('읽을 수 없는 내용 … sheet11.xml 부분의 수식'). Workbooks that hold no real
formulas (산출근거, Cable_JB_Tray_Schedule, 리비전 대조) call text_only() just before saving."""


def text_only(wb):
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"
    return wb
