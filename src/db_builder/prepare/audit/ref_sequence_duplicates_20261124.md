# Ref 完全同序列冗余审计

- 输入：`Plant_Virus_Ref.Info.tsv` / `Plant_Virus_Ref.fasta`
- 记录数：8,787
- 完全重复组：193；冗余记录：212
- 去重后记录数：8,575
- TaxID：6,698 → 6,550（跨 TaxID 重复组 168）
- Species_ICTV 标签：5,232 → 5,185
- RefSeq+GenBank 双份组：144

## 冗余量最大的物种

- Emaravirus kiwii: 12 组
- New World begomovirus associated satellite DNA: 12 组
- Fijivirus fijiense: 10 组
- Dioscorea bacilliform virus: 9 组
- Pistacia emaravirus: 8 组
- Emaravirus pistaciae: 8 组
- Rose cryptic virus 1: 6 组
- Bhendi yellow vein India virus: 6 组
- Begomovirus solanumflavuschinaense: 6 组
- Arceuthobium sichuanense virus 1: 5 组
- Emaravirus visci: 5 组
- Fabavirus persicae: 4 组

## 前 15 组明细

| 组 | n | 保留 | 丢弃 | TaxID | 物种 |
|---:|---:|---|---|---|---|
| 1 | 2 | NC_083851.1 | BK010826.1 | 2283315 / 3121202 | Bird's-foot trefoil nucleorhabdovirus / Betanucleorhabdovirus loti |
| 2 | 2 | NC_077800.1 | KY867751.1 | 2038685 / 3118659 | Fabavirus persicae / Fabavirus persicae |
| 3 | 2 | NC_077801.1 | KY867750.1 | 2038685 / 3118659 | Fabavirus persicae / Fabavirus persicae |
| 4 | 2 | NC_077802.1 | KT444610.1 | 1046573 / 2560837 | Begomovirus asystasiaprimi / Begomovirus asystasiatertii |
| 5 | 2 | NC_077803.1 | KT444609.1 | 1046573 / 2560837 | Begomovirus asystasiaprimi / Begomovirus asystasiatertii |
| 6 | 2 | NC_078016.1 | MH727576.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 7 | 2 | NC_078017.1 | MH727578.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 8 | 2 | NC_078018.1 | MH727579.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 9 | 2 | NC_078019.1 | MH727572.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 10 | 2 | NC_078020.1 | MH727573.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 11 | 2 | NC_078021.1 | MH727577.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 12 | 2 | NC_078022.1 | MH727574.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 13 | 2 | NC_078023.1 | MH727575.1 | 2507689 / 2848035 | Pistacia emaravirus / Emaravirus pistaciae |
| 14 | 2 | NC_078448.1 | MW648513.1 | 2755145 / 2814413 | Laulavirus gammaviticulum / Grapevine-associated phenui-like virus 1 |
| 15 | 2 | NC_078466.1 | MF918569.1 | 2058093 / 2848052 | Red clover varicosavirus / Varicosavirus trifolii |
