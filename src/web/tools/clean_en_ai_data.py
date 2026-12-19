# -*- coding: utf-8 -*-
"""Clean Chinese names/phrases from English AI summaries and guides.

The English caches under ``data/site/virus_ai_summaries/*.en.json`` and
``data/site/virus_ai_guides/*.en.json`` were generated from bilingual source
records and can embed Chinese host names, virus names and source metadata
(``Host: 番茄``, ``未提及``, ``The Chinese name is **番茄黄化曲叶病毒**``).

This tool replaces known Chinese terms with English using dictionaries built
from the site's own bilingual data (virus profiles, gallery host pairs,
i18n vocab, name pairs in the corpus) plus a curated biology/host glossary,
then removes any remaining CJK runs and tidies punctuation.

Usage:
    python tools/clean_en_ai_data.py --root data/site            # dry run
    python tools/clean_en_ai_data.py --root data/site --write
    python tools/clean_en_ai_data.py --root data/site --write --sample 3
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
FUNC_CHARS = set("和与及等如的在为是有对从到或并而")

# Curated glossary: hosts, symptoms, biology terms, common metadata phrases.
BASE_TERMS: dict[str, str] = {
    # metadata / common
    "未提及": "not mentioned",
    "收录": "includes",
    "具有": "has",
    "含有": "contains",
    "包含": "contains",
    "共计": "totaling",
    "超过": "more than",
    "约为": "about",
    "约": "about",
    "多种植物病毒": "multiple plant viruses",
    "花椰菜等十字花科植物": "cauliflower and other cruciferous plants",
    "及指示植物": "and indicator plants",
    "葫芦科作物": "cucurbit crops",
    "病毒属和葡萄病毒属": "virus genus and grapevine virus genus",
    "花叶病毒以及两种新病毒": "mosaic virus and two new viruses",
    "综述涵盖多种通过不同途径传播的病毒": "review covering viruses transmitted by multiple routes",
    "综述未指定具体作物": "review does not specify the crop",
    "涉及多种寄主植物": "involving multiple host plants",
    "同时检测到": "also detected",
    "及其相关病毒复合体": "and associated virus complex",
    "种不同植物物种": "plant species",
    "未提及具体病毒名称": "specific virus name not mentioned",
    "和路德维希亚叶扭曲": "and Ludwigia leaf distortion",
    "蜀葵黄色叶脉花叶病毒": "Hollyhock yellow vein mosaic virus",
    "胡萝卜斑驳矮化相关卫星": "carrot mottle dwarf associated satellite",
    "柑橘叶斑病毒": "Citrus leaf blotch virus",
    "烟草曲叶普洱病毒": "Tobacco curly shoot virus",
    "红雀珊瑚": "red bird cactus",
    "蜡菊": "strawflower",
    "蓖麻": "castor",
    "印楝": "neem",
    "假连翘": "golden dewdrop",
    "万寿菊": "marigold",
    "醋栗": "currant",
    "绛三叶": "crimson clover",
    "马豆": "horse bean",
    "宿主范围广": "wide host range",
    "为主要研究对象": "as the main study subject",
    "辅以": "supplemented by",
    "圆叶葡萄": "Vitis rotundifolia",
    "夏葡萄": "Vitis aestivalis",
    "西蜀苘麻": "Abutilon theophrasti",
    "未注明": "not specified",
    "未指定具体名称": "not specified",
    "未指定具体": "not specified",
    "未指定": "not specified",
    "未具体指定": "not specified",
    "未具体说明": "not specified",
    "未具体指明": "not specified",
    "未具体种": "not specified",
    "未提及具体病毒名称": "not mentioned",
    "未指定具体病毒名称": "not specified",
    "综述未指定具体作物": "review does not specify the crop",
    "综述涵盖多种通过不同途径传播的病毒": "review covering viruses transmitted by multiple routes",
    "涉及多种寄主植物": "involving multiple host plants",
    "涉及多种": "involving multiple",
    "为研究对象": "as the study subject",
    "为主要研究对象": "as the main study subject",
    "为主要研究": "as the main study",
    "同时检测到": "also detected",
    "同时检出": "also detected",
    "检测到": "detected",
    "检出": "detected",
    "检测": "detection",
    "鉴定": "identification",
    "identified": "identified",
    "发现": "found",
    "报道": "reported",
    "首次": "first",
    "研究": "study",
    "综述": "review",
    "调查": "survey",
    "分析": "analysis",
    "实验": "experiment",
    "试验": "trial",
    "包括": "including",
    "以及": "and",
    "及其相关病毒复合体": "and associated virus complex",
    "及其伴生卫星": "and associated satellite",
    "及其伴随的": "and associated",
    "及其卫星": "and its satellite",
    "及其": "and its",
    "及其他烟草花叶病毒属成员": "and other Tobamovirus members",
    "及其他多种植物病毒": "and other multiple plant viruses",
    "以及其他": "and other",
    "以及已报道的": "and previously reported",
    "以及": "and",
    "等属": "and other genera",
    "等豆科植物": "and other legumes",
    "等十字花科植物": "and other cruciferous plants",
    "等病毒": "and other viruses",
    "等植物": "and other plants",
    "等作物": "and other crops",
    "等多个": "and multiple",
    "等": "etc.",
    "和": "and",
    "与": "and",
    "及": "and",
    "或": "or",
    "如": "such as",
    "例如": "for example",
    "主要": "main",
    "次要": "minor",
    "多种植物病毒": "multiple plant viruses",
    "多种植物": "multiple plants",
    "多种病毒": "multiple viruses",
    "多种作物": "multiple crops",
    "多种": "multiple",
    "其他": "other",
    "其它": "other",
    "种不同植物物种": "plant species",
    "种不同植物": "plant species",
    "种不同": "different",
    "个属": "genera",
    "个科": "families",
    "个种": "species",
    "个分离物": "isolates",
    "个株系": "strains",
    "株": "plant",
    "品种包括": "varieties include",
    "克罗地亚本土品种": "Croatian local varieties",
    "本土品种": "local varieties",
    "栽培品种": "cultivars",
    "品种": "variety",
    "品系": "line",
    "株系": "strain",
    "分离株": "isolate",
    "分离物": "isolate",
    "变种": "variant",
    "亚种": "subspecies",
    "种": "species",
    "属": "genus",
    "科": "family",
    "目": "order",
    "纲": "class",
    "门": "phylum",
    "域": "realm",
    "病毒属": "virus genus",
    "病毒科": "virus family",
    "科病毒": "family virus",
    "属病毒": "genus virus",
    "类病毒": "viroid",
    "病毒": "virus",
    "植物病毒": "plant virus",
    "植物": "plant",
    "作物": "crop",
    "农作物": "crop",
    "栽培作物": "cultivated crops",
    "经济作物": "cash crops",
    "葫芦科作物": "cucurbit crops",
    "豆科作物": "legume crops",
    "豆科植物": "legumes",
    "茄科植物": "solanaceous plants",
    "十字花科植物": "cruciferous plants",
    "禾本科植物": "grasses",
    "木本植物": "woody plants",
    "草本植物": "herbaceous plants",
    "观赏植物": "ornamental plants",
    "花卉": "ornamental plants",
    "杂草": "weeds",
    "野生植物": "wild plants",
    "寄主植物": "host plant",
    "寄主": "host",
    "宿主": "host",
    "寄主范围": "host range",
    "宿主范围": "host range",
    "宿主范围广": "wide host range",
    "田间": "field",
    "大田": "field",
    "温室": "greenhouse",
    "温室和大田植物": "greenhouse and field plants",
    "土壤": "soil",
    "种子": "seed",
    "种苗": "seedling",
    "苗木": "nursery stock",
    "嫁接": "grafting",
    "汁液": "sap",
    "机械传播": "mechanical transmission",
    "传播途径": "transmission route",
    "传播": "transmission",
    "介体": "vector",
    "媒介": "vector",
    "媒介昆虫": "insect vector",
    "昆虫": "insect",
    "蚜虫": "aphid",
    "粉虱": "whitefly",
    "烟粉虱": "Bemisia tabaci",
    "蓟马": "thrips",
    "叶蝉": "leafhopper",
    "飞虱": "planthopper",
    "螨": "mite",
    "线虫": "nematode",
    "真菌": "fungus",
    "细菌": "bacterium",
    "酵母": "yeast",
    "藻类": "algae",
    "绿藻": "green algae",
    "原生生物": "protist",
    "地衣": "lichen",
    "花粉": "pollen",
    "蜂蜜": "honey",
    "蜂": "bee",
    "蚕": "silkworm",
    "鱼": "fish",
    "虾": "shrimp",
    "蟹": "crab",
    "人类": "human",
    "患者": "patient",
    "患者（人类）": "patient (human)",
    "动物": "animal",
    "哺乳动物": "mammal",
    "脊椎动物": "vertebrate",
    "无脊椎动物": "invertebrate",
    # symptoms / parts
    "无症状": "asymptomatic",
    "潜伏": "latent",
    "系统性": "systemic",
    "局部": "local",
    "症状": "symptom",
    "叶片": "leaf",
    "叶": "leaf",
    "果实": "fruit",
    "花": "flower",
    "茎": "stem",
    "根": "root",
    "整株": "whole plant",
    "坏死": "necrosis",
    "黄化": "yellowing",
    "花叶": "mosaic",
    "斑驳": "mottle",
    "褪绿": "chlorosis",
    "卷叶": "leaf curl",
    "矮化": "stunting",
    "畸形": "distortion",
    "条斑": "streak",
    "环斑": "ringspot",
    "斑点": "spotting",
    "病斑": "lesion",
    "皱缩": "wrinkling",
    "皱叶": "rugose leaf",
    "脉带": "vein banding",
    "耳突": "enation",
    "矮缩": "dwarfing",
    "衰退": "decline",
    "疱斑": "blister",
    "粗糙": "roughness",
    "回枯": "dieback",
    "虫瘿": "gall",
    "线叶": "filiform leaf",
    "束顶": "bunchy top",
    "黄脉": "yellow vein",
    "明脉": "vein clearing",
    "萎蔫": "wilting",
    "古铜化": "bronzing",
    "橡叶": "oak-leaf pattern",
    "斑块": "blotch",
    "卷曲": "curling",
    "线纹": "line pattern",
    "蚀纹": "etching",
    "黄斑": "yellow spot",
    "丛生": "bunching",
    "红化": "reddening",
    "蕨叶": "fern-leaf",
    "青枯": "green wilt",
    "黄化花叶": "yellow mosaic",
    "焦枯": "scorch",
    "溃疡": "canker",
    "变叶": "leaf distortion",
    "巨芽": "big bud",
    "果实畸形": "fruit distortion",
    "种粒变色": "seed discoloration",
    "腐烂": "rot",
    "花叶斑驳": "mosaic mottle",
    "茎陷": "stem pitting",
    # genomics / lab
    "基因组": "genome",
    "序列": "sequence",
    "核酸": "nucleic acid",
    "蛋白": "protein",
    "外壳蛋白": "coat protein",
    "复制酶": "replicase",
    "运动蛋白": "movement protein",
    "基因": "gene",
    "突变": "mutation",
    "重组": "recombination",
    "变异": "variation",
    "进化": "evolution",
    "系统发育": "phylogeny",
    "地理分布": "geographic distribution",
    "分布": "distribution",
    "发生": "occurrence",
    "流行": "epidemic",
    "发病率": "incidence",
    "产量": "yield",
    "损失": "loss",
    "抗性": "resistance",
    "抗病": "disease resistance",
    "防治": "control",
    "防控": "control",
    "管理": "management",
    "检疫": "quarantine",
    "法规": "regulations",
    "档案": "dossier",
    "总览": "overview",
    "概览": "overview",
    "模块": "module",
    "证据": "evidence",
    "来源": "source",
    "文献": "literature",
    "数据": "data",
    "样本": "sample",
    "采集": "collection",
    "地区": "region",
    "国家": "country",
    "省份": "province",
    "卫星": "satellite",
    "伴随卫星": "associated satellite",
    "双生病毒": "begomovirus",
    "暂定": "tentative",
    "暂定名": "tentative name",
    "新种": "new species",
    "新病毒": "new virus",
    "新属": "new genus",
    "辅以": "supplemented by",
    "涉及": "involving",
    "涵盖": "covering",
    "证明": "demonstrated",
    "表明": "indicated",
    "显示": "showed",
    "结果": "results",
    "方法": "methods",
    "结论": "conclusion",
    "背景": "background",
    "目的": "objective",
    # hosts
    "番茄": "tomato",
    "西红柿": "tomato",
    "辣椒": "pepper",
    "甜椒": "bell pepper",
    "茄子": "eggplant",
    "马铃薯": "potato",
    "土豆": "potato",
    "烟草": "tobacco",
    "普通烟": "Nicotiana tabacum",
    "本氏烟": "Nicotiana benthamiana",
    "本氏烟草": "Nicotiana benthamiana",
    "心叶烟": "Nicotiana glutinosa",
    "黄瓜": "cucumber",
    "西瓜": "watermelon",
    "甜瓜": "melon",
    "南瓜": "pumpkin",
    "西葫芦": "zucchini",
    "丝瓜": "luffa",
    "苦瓜": "bitter gourd",
    "冬瓜": "wax gourd",
    "葫芦": "bottle gourd",
    "豇豆": "cowpea",
    "菜豆": "common bean",
    "豆角": "yardlong bean",
    "豌豆": "pea",
    "蚕豆": "faba bean",
    "扁豆": "lablab",
    "绿豆": "mung bean",
    "红豆": "adzuki bean",
    "马豆": "horse bean",
    "大豆": "soybean",
    "花生": "peanut",
    "芝麻": "sesame",
    "向日葵": "sunflower",
    "油菜": "rapeseed",
    "甜菜": "sugar beet",
    "菠菜": "spinach",
    "芹菜": "celery",
    "香菜": "coriander",
    "莴苣": "lettuce",
    "生菜": "lettuce",
    "菊苣": "chicory",
    "胡萝卜": "carrot",
    "萝卜": "radish",
    "芜菁": "turnip",
    "芥菜": "mustard",
    "白菜": "Chinese cabbage",
    "甘蓝": "cabbage",
    "花椰菜": "cauliflower",
    "西兰花": "broccoli",
    "芥蓝": "Chinese broccoli",
    "洋葱": "onion",
    "大蒜": "garlic",
    "韭菜": "chives",
    "葱": "scallion",
    "姜": "ginger",
    "山药": "yam",
    "芋头": "taro",
    "甘薯": "sweet potato",
    "红薯": "sweet potato",
    "木薯": "cassava",
    "菊芋": "Jerusalem artichoke",
    "草莓": "strawberry",
    "葡萄": "grape",
    "葡萄树": "grapevine",
    "苹果": "apple",
    "梨": "pear",
    "桃": "peach",
    "杏": "apricot",
    "李": "plum",
    "樱桃": "cherry",
    "枣": "jujube",
    "柿": "persimmon",
    "石榴": "pomegranate",
    "无花果": "fig",
    "桑": "mulberry",
    "桑树": "mulberry",
    "猕猴桃": "kiwifruit",
    "柑橘": "citrus",
    "橙": "orange",
    "柚": "pomelo",
    "柠檬": "lemon",
    "香蕉": "banana",
    "菠萝": "pineapple",
    "芒果": "mango",
    "番木瓜": "papaya",
    "木瓜": "papaya",
    "百香果": "passion fruit",
    "火龙果": "dragon fruit",
    "荔枝": "lychee",
    "龙眼": "longan",
    "杨梅": "bayberry",
    "枇杷": "loquat",
    "橄榄": "olive",
    "椰子": "coconut",
    "油棕": "oil palm",
    "咖啡": "coffee",
    "可可": "cacao",
    "茶": "tea",
    "橡胶树": "rubber tree",
    "桉树": "eucalyptus",
    "杨树": "poplar",
    "柳树": "willow",
    "松树": "pine",
    "竹子": "bamboo",
    "水稻": "rice",
    "小麦": "wheat",
    "大麦": "barley",
    "玉米": "maize",
    "高粱": "sorghum",
    "谷子": "foxtail millet",
    "燕麦": "oat",
    "黑麦": "rye",
    "荞麦": "buckwheat",
    "薏苡": "adlay",
    "棉花": "cotton",
    "陆地棉": "upland cotton",
    "亚洲棉": "Asiatic cotton",
    "海岛棉": "sea-island cotton",
    "苎麻": "ramie",
    "黄麻": "jute",
    "红麻": "kenaf",
    "亚麻": "flax",
    "大麻": "hemp",
    "红花": "safflower",
    "蓖麻": "castor",
    "紫苏": "perilla",
    "薄荷": "mint",
    "薰衣草": "lavender",
    "万寿菊": "marigold",
    "菊花": "chrysanthemum",
    "康乃馨": "carnation",
    "玫瑰": "rose",
    "百合": "lily",
    "郁金香": "tulip",
    "兰花": "orchid",
    "唐菖蒲": "gladiolus",
    "鸢尾": "iris",
    "天竺葵": "geranium",
    "牵牛花": "morning glory",
    "紫茉莉": "mirabilis",
    "鸡冠花": "cockscomb",
    "凤仙花": "impatiens",
    "蜀葵": "hollyhock",
    "锦葵": "mallow",
    "秋葵": "okra",
    "木槿": "hibiscus",
    "苜蓿": "alfalfa",
    "紫花苜蓿": "alfalfa",
    "三叶草": "clover",
    "白三叶草": "white clover",
    "红三叶草": "red clover",
    "绛三叶": "crimson clover",
    "莳萝": "dill",
    "醋栗": "currant",
    "黑加仑": "blackcurrant",
    "醋栗": "currant",
    "黑莓": "blackberry",
    "树莓": "raspberry",
    "蓝莓": "blueberry",
    "蔓越莓": "cranberry",
    "啤酒花": "hop",
    "甜叶菊": "stevia",
    "人参": "ginseng",
    "三七": "Panax notoginseng",
    "丹参": "Salvia miltiorrhiza",
    "黄芪": "Astragalus",
    "甘草": "licorice",
    "枸杞": "goji",
    "金银花": "honeysuckle",
    "菊花": "chrysanthemum",
    "薄荷": "mint",
    "罗勒": "basil",
    "迷迭香": "rosemary",
    "百里香": "thyme",
    "牛至": "oregano",
    "鼠尾草": "sage",
    "香蜂草": "lemon balm",
    "马鞭草": "verbena",
    "假连翘": "golden dewdrop",
    "红雀珊瑚": "red bird cactus",
    "蜡菊": "strawflower",
    "印楝": "neem",
    "曼陀罗": "Datura stramonium",
    "拟南芥": "Arabidopsis thaliana",
    "藜": "Chenopodium",
    "苋菜": "amaranth",
    "尾穗苋": "Amaranthus hypochondriacus",
    "苋色藜": "Chenopodium amaranticolor",
    "昆诺阿藜": "Chenopodium quinoa",
    "千日红": "Gomphrena globosa",
    "商陆": "Phytolacca",
    "豇豆": "cowpea",
    "菜豆": "common bean",
    # countries / regions
    "中国": "China",
    "美国": "USA",
    "日本": "Japan",
    "韩国": "South Korea",
    "印度": "India",
    "巴西": "Brazil",
    "法国": "France",
    "德国": "Germany",
    "英国": "the United Kingdom",
    "意大利": "Italy",
    "西班牙": "Spain",
    "荷兰": "the Netherlands",
    "澳大利亚": "Australia",
    "加拿大": "Canada",
    "墨西哥": "Mexico",
    "阿根廷": "Argentina",
    "南非": "South Africa",
    "埃及": "Egypt",
    "土耳其": "Türkiye",
    "伊朗": "Iran",
    "以色列": "Israel",
    "沙特阿拉伯": "Saudi Arabia",
    "泰国": "Thailand",
    "越南": "Viet Nam",
    "印度尼西亚": "Indonesia",
    "马来西亚": "Malaysia",
    "菲律宾": "the Philippines",
    "巴基斯坦": "Pakistan",
    "孟加拉国": "Bangladesh",
    "新西兰": "New Zealand",
    "俄罗斯": "Russia",
    "乌克兰": "Ukraine",
    "波兰": "Poland",
    "匈牙利": "Hungary",
    "捷克": "Czechia",
    "希腊": "Greece",
    "葡萄牙": "Portugal",
    "比利时": "Belgium",
    "瑞士": "Switzerland",
    "奥地利": "Austria",
    "瑞典": "Sweden",
    "挪威": "Norway",
    "丹麦": "Denmark",
    "芬兰": "Finland",
    "爱尔兰": "Ireland",
    "哥伦比亚": "Colombia",
    "秘鲁": "Peru",
    "智利": "Chile",
    "厄瓜多尔": "Ecuador",
    "委内瑞拉": "Venezuela",
    "肯尼亚": "Kenya",
    "尼日利亚": "Nigeria",
    "摩洛哥": "Morocco",
    "阿尔及利亚": "Algeria",
    "突尼斯": "Tunisia",
    "乌干达": "Uganda",
    "坦桑尼亚": "Tanzania",
    "津巴布韦": "Zimbabwe",
    "赞比亚": "Zambia",
    "台湾": "Taiwan",
    "香港": "Hong Kong",
    "澳门": "Macao",
    "塞尔维亚": "Serbia",
    "克罗地亚": "Croatia",
    "斯洛文尼亚": "Slovenia",
    "斯洛伐克": "Slovakia",
    "罗马尼亚": "Romania",
    "保加利亚": "Bulgaria",
    "立陶宛": "Lithuania",
    "拉脱维亚": "Latvia",
    "爱沙尼亚": "Estonia",
    "白俄罗斯": "Belarus",
    "哈萨克斯坦": "Kazakhstan",
    "乌兹别克斯坦": "Uzbekistan",
    "吉尔吉斯斯坦": "Kyrgyzstan",
    "塔吉克斯坦": "Tajikistan",
    "土库曼斯坦": "Turkmenistan",
    "阿塞拜疆": "Azerbaijan",
    "亚美尼亚": "Armenia",
    "格鲁吉亚": "Georgia",
    "约旦": "Jordan",
    "黎巴嫩": "Lebanon",
    "叙利亚": "Syria",
    "伊拉克": "Iraq",
    "阿曼": "Oman",
    "阿联酋": "the United Arab Emirates",
    "卡塔尔": "Qatar",
    "科威特": "Kuwait",
    "巴林": "Bahrain",
    "也门": "Yemen",
    "塞浦路斯": "Cyprus",
    "马耳他": "Malta",
    "冰岛": "Iceland",
    "卢森堡": "Luxembourg",
    "摩尔多瓦": "Moldova",
    "阿尔巴尼亚": "Albania",
    "哥斯达黎加": "Costa Rica",
    "巴拿马": "Panama",
    "危地马拉": "Guatemala",
    "洪都拉斯": "Honduras",
    "萨尔瓦多": "El Salvador",
    "尼加拉瓜": "Nicaragua",
    "古巴": "Cuba",
    "多米尼加": "the Dominican Republic",
    "海地": "Haiti",
    "牙买加": "Jamaica",
    "波多黎各": "Puerto Rico",
    "乌拉圭": "Uruguay",
    "巴拉圭": "Paraguay",
    "玻利维亚": "Bolivia",
    "苏里南": "Suriname",
    "圭亚那": "Guyana",
    "加纳": "Ghana",
    "科特迪瓦": "Côte d'Ivoire",
    "塞内加尔": "Senegal",
    "马里": "Mali",
    "布基纳法索": "Burkina Faso",
    "尼日尔": "Niger",
    "乍得": "Chad",
    "苏丹": "Sudan",
    "埃塞俄比亚": "Ethiopia",
    "索马里": "Somalia",
    "卢旺达": "Rwanda",
    "布隆迪": "Burundi",
    "喀麦隆": "Cameroon",
    "刚果": "Congo",
    "加蓬": "Gabon",
    "安哥拉": "Angola",
    "莫桑比克": "Mozambique",
    "马达加斯加": "Madagascar",
    "毛里求斯": "Mauritius",
    "留尼汪": "Réunion",
    "斐济": "Fiji",
    "巴布亚新几内亚": "Papua New Guinea",
    "萨摩亚": "Samoa",
    "汤加": "Tonga",
    "瓦努阿图": "Vanuatu",
    "所罗门群岛": "Solomon Islands",
    "马尔代夫": "Maldives",
    "尼泊尔": "Nepal",
    "不丹": "Bhutan",
    "斯里兰卡": "Sri Lanka",
    "缅甸": "Myanmar",
    "老挝": "Laos",
    "柬埔寨": "Cambodia",
    "文莱": "Brunei",
    "东帝汶": "Timor-Leste",
    "蒙古": "Mongolia",
    "朝鲜": "North Korea",
}


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def build_dictionary(root: Path, corpus_files: list[Path]) -> dict[str, str]:
    data_dir = root
    docs_data = data_dir
    repo_root = data_dir
    # root is data/site normally
    docs = data_dir.parent
    repo = docs.parent

    D: dict[str, str] = {}

    def add(zh, en):
        zh = str(zh or "").strip()
        en = str(en or "").strip()
        if not zh or not en or not CJK_RE.search(zh) or CJK_RE.search(en):
            return
        if len(zh) > 40 or len(en) > 120:
            return
        if not re.search(r"[A-Za-z]", en):
            return
        D.setdefault(zh, en)

    for zh, en in BASE_TERMS.items():
        add(zh, en)

    # 1) virus profile Chinese names -> English common name
    for f in sorted(data_dir.glob("virus_pages/*.json")):
        d = _load_json(f)
        if isinstance(d, dict) and d.get("zh"):
            add(d["zh"], d.get("name") or d.get("ictv"))

    # 2) gallery host pairs (Chinese <-> Latin/English)
    gal = _load_json(data_dir / "unified_gallery.json")
    if isinstance(gal, list):
        for r in gal:
            cn = r.get("hosts_cn") or []
            la = r.get("hosts_latin") or []
            hs = r.get("hosts") or []
            for i, c in enumerate(cn):
                en = None
                if i < len(la) and isinstance(la[i], dict):
                    en = la[i].get("cn") or la[i].get("latin")
                if not en and i < len(hs):
                    en = hs[i]
                if en:
                    add(c, en)

    # 3) i18n vocabularies (hosts/symptoms/biology terms)
    for name in ("i18n_photos.json", "i18n_vocab.json"):
        d = _load_json(data_dir / name)
        if isinstance(d, dict):
            for k, v in (d.get("zh2en") or {}).items():
                if len(k) <= 40 and len(v) <= 120:
                    add(k, v)

    # 4) guide module zh <-> label pairs
    for f in sorted(data_dir.glob("virus_ai_guides/*.zh.json"))[:2000]:
        d = _load_json(f)
        if not isinstance(d, dict):
            continue
        for mod in d.get("modules") or []:
            if isinstance(mod, dict) and mod.get("zh") and mod.get("label"):
                add(mod["zh"], mod["label"])

    # 5) name pairs already present in the English corpus: 中文名 (English name)
    pat1 = re.compile(
        r"([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9·\-\s]{1,28}?)\s*[（(]"
        r"([A-Z][A-Za-z0-9 .'\-/]{1,70})(?:,\s*[A-Z0-9\-]+)?[)）]"
    )
    pat2 = re.compile(
        r"([A-Z][A-Za-z0-9 .'\-]{2,70})\s*[（(]([\u4e00-\u9fff][\u4e00-\u9fff·\-\s]{1,24})[)）]"
    )
    for f in corpus_files:
        try:
            s = f.read_text(encoding="utf-8")
        except Exception:
            continue
        for m in pat1.finditer(s):
            zh = m.group(1).strip()
            en = m.group(2).strip()
            if zh[0] in "和与及等如的在于为是有对从到或并而" or zh.endswith("等"):
                continue
            if re.search(r"[a-z]", en) and not re.search(r"[，。；：、（）()]", zh):
                add(zh, en)
        for m in pat2.finditer(s):
            zh = m.group(2).strip()
            if zh[0] in "和与及等如的在于为是有对从到或并而" or zh.endswith("等"):
                continue
            add(zh, m.group(1).strip())
    return D


def _normalize_punct(s: str) -> str:
    table = {
        "，": ", ", "。": ". ", "；": "; ", "：": ": ", "（": " (", "）": ") ",
        "、": ", ", "“": '"', "”": '"', "‘": "'", "’": "'", "《": '"', "》": '"',
        "？": "? ", "！": "! ", "【": "[", "】": "]", "　": " ", "％": "%",
    }
    for k, v in table.items():
        s = s.replace(k, v)
    return s


def _dedupe_parens(s: str) -> str:
    def repl(m):
        outer, inside = m.group(1), m.group(2)
        parts = [p.strip() for p in inside.split(",") if p.strip()]
        if parts:
            p0 = parts[0].strip().lower()
            o = outer.strip().lower()
            if p0 == o or o.endswith(" " + p0):
                rest = ", ".join(parts[1:])
                return outer + (f" ({rest})" if rest else "")
        return m.group(0)
    return re.sub(r"([A-Za-z][A-Za-z0-9 .\-]{2,90}?) \(([^()]{2,120})\)", repl, s)


class Cleaner:
    def __init__(self, terms: dict[str, str]):
        self.terms = terms
        self.by_first: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for zh in sorted(terms, key=len, reverse=True):
            self.by_first[zh[0]].append((zh, terms[zh]))

    def clean(self, s: str) -> str:
        if not s or not CJK_RE.search(s):
            return s
        # specific patterns first
        s = re.sub(r"The Chinese name is\s*\*\*[^*]+\*\*\s*\(([^)]+)\)[;,]?\s*", r"Also known as \1; ", s)
        s = re.sub(r"The Chinese name is\s*\*\*[^*]+\*\*[.;,]?\s*", "", s)
        s = re.sub(r"中文名(?:称)?[是为：:\s]*\*\*[^*]+\*\*\s*(?:\(([^)]+)\))?[;，,]?\s*",
                   lambda m: ("Also known as " + m.group(1) + "; ") if m.group(1) else "", s)
        s = _normalize_punct(s)

        out: list[str] = []
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if CJK_RE.match(ch):
                hit = None
                for zh, en in self.by_first.get(ch, ()):
                    if s.startswith(zh, i):
                        if len(zh) == 1 and zh in FUNC_CHARS:
                            prev = s[i - 1] if i > 0 else ""
                            nxt = s[i + len(zh)] if i + len(zh) < n else ""
                            prev_ok = bool(prev) and not CJK_RE.match(prev)
                            next_ok = bool(nxt) and not CJK_RE.match(nxt)
                            if not (prev_ok or next_ok):
                                continue
                        hit = (zh, en)
                        break
                if hit:
                    out.append(" " + hit[1] + " ")
                    i += len(hit[0])
                else:
                    # drop one CJK char, keep word separation
                    if not out or out[-1] != " ":
                        out.append(" ")
                    i += 1
            else:
                out.append(ch)
                i += 1
        s = "".join(out)

        # metadata values that became empty -> not specified
        lines = []
        for line in s.split("\n"):
            m = re.match(r"^(\s*(?:Host|Virus)\s*:\s*)(.*)$", line)
            if m:
                val = m.group(2).strip()
                if not re.search(r"[A-Za-z]", val):
                    line = m.group(1) + "not specified"
            lines.append(line)
        s = "\n".join(lines)

        # tidy punctuation / spaces
        s = _dedupe_parens(s)
        s = re.sub(r"\(\s*\)", "", s)
        s = re.sub(r"\[\s*\]", "", s)
        s = re.sub(r"\{\s*\}", "", s)
        s = re.sub(r"\s+([,.;:!?])", r"\1", s)
        s = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", s)
        s = re.sub(r"\.\s*\.(?!\.)", ".", s)
        s = re.sub(r"\(\s*([,;:.])+\s*\)", "", s)
        s = re.sub(r"\(\s+", "(", s)
        s = re.sub(r"\s+\)", ")", s)
        s = re.sub(r"[ \t]{2,}", " ", s)
        s = re.sub(r" +([,.;:])", r"\1", s)
        s = re.sub(r" +\n", "\n", s)
        s = re.sub(r"\n[ \t]+", "\n", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
        s = CJK_RE.sub("", s)
        s = re.sub(r"\bhas includes\b", "includes", s, flags=re.I)
        s = re.sub(r"\bhas contains\b", "contains", s, flags=re.I)
        s = re.sub(r"\bis includes\b", "includes", s, flags=re.I)
        s = re.sub(r"[ \t]{2,}", " ", s)
        return s.strip()


def transform(obj, cleaner: Cleaner, stats: Counter):
    if isinstance(obj, str):
        if CJK_RE.search(obj):
            new = cleaner.clean(obj)
            if new != obj:
                stats["strings"] += 1
            if CJK_RE.search(new):
                stats["residual"] += 1
            return new
        return obj
    if isinstance(obj, list):
        return [transform(v, cleaner, stats) for v in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            # modules[].zh in .en.json: keep an English label rather than a Chinese one
            if k == "zh" and isinstance(v, str) and CJK_RE.search(v) and isinstance(obj.get("label"), str):
                out[k] = obj["label"]
                stats["strings"] += 1
                continue
            out[k] = transform(v, cleaner, stats)
        return out
    return obj


def write_json_like(path: Path, data, original: str) -> None:
    if original.startswith('{\n  "'):
        indent = 2
    elif original.startswith('{\n "'):
        indent = 1
    else:
        indent = None
    text = json.dumps(data, ensure_ascii=False, indent=indent)
    if original.endswith("\n"):
        text += "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_clean_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default="data/site", help="data/site directory")
    ap.add_argument("--write", action="store_true", help="write changes (default: dry run)")
    ap.add_argument("--sample", type=int, default=0, help="print N before/after samples")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args(argv)

    root = Path(args.root)
    if not (root / "virus_ai_summaries").is_dir():
        print("missing", root / "virus_ai_summaries", file=sys.stderr)
        return 2
    files = sorted(list((root / "virus_ai_summaries").glob("*.en.json")) +
                   list((root / "virus_ai_guides").glob("*.en.json")))
    if args.limit:
        files = files[:args.limit]
    print("files", len(files), flush=True)
    terms = build_dictionary(root, files)
    print("dictionary", len(terms), flush=True)
    cleaner = Cleaner(terms)
    stats = Counter()
    changed = 0
    samples = 0
    for idx, path in enumerate(files, 1):
        original = path.read_text(encoding="utf-8", errors="replace")
        if not CJK_RE.search(original):
            continue
        try:
            data = json.loads(original)
        except Exception as e:
            stats["parse_error"] += 1
            continue
        before_st = Counter(stats)
        new = transform(data, cleaner, stats)
        if stats["strings"] != before_st["strings"]:
            changed += 1
            if args.sample and samples < args.sample:
                samples += 1
                def find_first(a, b, path_="root"):
                    if isinstance(a, str) and a != b:
                        print(f"--- {path.name} {path_}\nBEFORE: {a[:400]!r}\nAFTER : {b[:400]!r}")
                        return True
                    if isinstance(a, dict) and isinstance(b, dict):
                        for k in a:
                            if k in b and find_first(a[k], b[k], path_ + "." + str(k)):
                                return True
                    if isinstance(a, list) and isinstance(b, list):
                        for i, (x, y) in enumerate(zip(a, b)):
                            if find_first(x, y, path_ + f"[{i}]"):
                                return True
                    return False
                find_first(data, new)
            if args.write:
                write_json_like(path, new, original)
        if idx % 1000 == 0:
            print("...", idx, "changed", changed, "strings", stats["strings"], flush=True)
    print(json.dumps({
        "files": len(files), "changed_files": changed,
        "changed_strings": stats["strings"], "residual_cjk_strings": stats["residual"],
        "parse_error": stats["parse_error"], "written": bool(args.write),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
