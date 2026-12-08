# Bangla invoice photo: OCR test

A Bangladeshi invoice in Bangla script with Bangla digits, photographed at an angle on a desk (uneven light, shadow, noise, blur, JPEG). Files: `app/evaluation/dataset/bangla/`.

| Engine / image | Time | Bangla character accuracy | Key values read |
|---|---|---|---|
| paddleocr / photo | 1.1s | 18.0% | 0/11 |
| paddleocr / clean | 1.39s | 14.8% | 0/11 |
| indra / photo | 0.22s | 94.0% | 8/11 |
| indra / clean | 0.18s | 96.7% | 9/11 |
| easyocr / photo | 9.23s | 94.8% | 8/11 |
| easyocr / clean | 6.15s | 89.9% | 5/11 |
| indra_easyocr / photo | 4.36s | 97.5% | 11/11 |
| indra_easyocr / clean | 4.73s | 99.2% | 11/11 |

## Key values (photo)

| Value | paddleocr / photo | indra / photo | easyocr / photo | indra_easyocr / photo |
|---|---|---|---|---|
| supplier: রহমান ট্রেডার্স | **no** | yes | yes | yes |
| customer: করিম এন্টারপ্রাইজ | **no** | yes | **no** | yes |
| invoice no: ১০৪৭ | **no** | yes | yes | yes |
| date: ১৫/০৩/২০২৬ | **no** | yes | yes | yes |
| item 1: চাল (মিনিকেট) ৫০ কেজি | **no** | yes | yes | yes |
| item 2: সয়াবিন তেল ৫ লিটার | **no** | yes | **no** | yes |
| item 3: চিনি ১ কেজি | **no** | yes | yes | yes |
| item 4: মসুর ডাল | **no** | yes | **no** | yes |
| subtotal: ১১,৫৫০.০০ | **no** | **no** | yes | yes |
| vat: ৫৭৭.৫০ | **no** | **no** | yes | yes |
| total: ১২,১২৭.৫০ | **no** | **no** | yes | yes |

## Gemini extraction from each engine's text (photo)

| Check | paddleocr / photo | indra / photo | easyocr / photo | indra_easyocr / photo |
|---|---|---|---|---|
| supplier | **no** | yes | yes | yes |
| customer | **no** | yes | **no** | yes |
| invoice number | **no** | yes | yes | yes |
| date | **no** | yes | yes | yes |
| subtotal | **no** | **no** | yes | yes |
| tax | **no** | **no** | yes | yes |
| tax_rate | **no** | yes | yes | yes |
| total | **no** | **no** | yes | yes |
| currency | **no** | **no** | **no** | **no** |
| line items (count) | **no** | yes | yes | yes |
| line amounts | **no** | yes | yes | yes |

## OCR text of the photo

### paddleocr / photo

```
ARN
201510
(211:0>955-208469
51611F
4/00/2026
51611:5089
CPO:  ERC
(2TG(5)
\(5
9219
9C9 F49
52
,800
0,200
27
5T)O
>
0,800
6α0
8
SICOG& GE
2
>,200
>20
so
6
α
αα0
>s0
T
8
>5,440.00
GN:
GSIG(2%):
099.00
632,229.00
XA(2
O G
517, WIKIE WISICA
86
```

### indra / photo

```
রহমান ট্রেডার্স
5২৩ মতিত্মিল বাণিজ্যিক এলাকা, ঢাকা-১০০০
মোবাইল: ০১৭১১-২৩৪৫৬৭
চালান
তারিখ: ১৫/০৩/২০২৬
চালান নং: ১০৪৭
ঠিকানা: আগ্রাবাদ, চট্টগ্রাম
ক্রেতা: করিম এন্টারপ্রাইজ
মোট (b)
দর (b)
পরিমাণ
পণ্যের বিবরণ
ক্রমিক
৬,৪००
,০০
২ ব্তা
চাল (মিনিকেট) ৫০ কেজি
y
.800
৮৫০
8
সয়াবিন তেল ৫ লিটার
১,२००
১২০
0
চিনি ১ কেজি
৩
৫৫০
৫ কেজি
0
মসুর ডাল
8
3,400.00
উপমোট:
99.0
ভ্যাট (৫%):
6,29.0
সর্বমোট:
কষায়: বারো হজার একশত সাতাশ টাকা পঞ্চাশ পয়সা মাত্র
ধন্যবাদ, আবার আসবেন
ষাক্ষর ও সিল
```

### easyocr / photo

```
রহমান ট্রেডার্স
১২৩ মতিঝিল বাণিজ্যিক এলাকা; ঢাকা-১০০০
মোবাইল: ০১৭১১-২৩৪৫৬৭
চালান
তারিখ: ১৫ /০৩/২০২৬
চালান নং: ১০৪৭
চট্টগ্রাম
ঠিকানা: আগ্রাবাদ
ক্রেতা; করিম এন্টাবপ্রাইজ
মোট (ঢ)
দর (ঢ)
পরিমাণ
পণ্যের বিবরণ
ক্রমিক
৬,৪০০
৩,২০০
২মতা
চাল (মিনিকেট) ৫০ কেজি
৩,৪০০
৮৫০
সয়াবিন তেল ৫ লিটাব
১,২০০
১২০
১০
চিনি ১ কেজি
৫৫০
৫ কেজি
১১০
মসব ডাল
১১৫৫০.০০
উপমোট:
৫৭৭.৫০
ভ্যাট (৫%):
ট ১২,১২৭.৫০
সর্বমোট:
কথায়: বারো হাজার একশত সাতাশ টাকা পঞ্চাশ পয়সা মাত্র
ধন্যবাদ; আবার আসবেন
স্বাক্ষর ও সিল
```

### indra_easyocr / photo

```
রহমান ট্রেডার্স
১২৩ মতিত্মিল বাণিজ্যিক এলাকা, ঢাকা-১০০০
মোবাইল: ০১৭১১-২৩৪৫৬৭
চালান
তারিখ: ১৫/০৩/২০২৬
চালান নং: ১০৪৭
ঠিকানা: আগ্রাবাদ, চট্টগ্রাম
ক্রেতা: করিম এন্টারপ্রাইজ
মোট (b)
দর (b)
পরিমাণ
পণ্যের বিবরণ
ক্রমিক
৬,৪০০
৩,২০০
২ ব্তা
চাল (মিনিকেট) ৫০ কেজি
১
৩,৪০০
৮৫০
8
সয়াবিন তেল ৫ লিটার
২
১,২০০
১২০
১০
চিনি ১ কেজি
৩
৫৫9
৫ কেজি
১১০
মসুর ডাল
8
১১,৫৫০.০০
উপমোট:
৫৭৭.৫০
ভ্যাট (৫%):
ট ১২,১২৭.৫০
সর্বমোট:
কষায়: বারো হজার একশত সাতাশ টাকা পঞ্চাশ পয়সা মাত্র
ধন্যবাদ, আবার আসবেন
ষাক্ষর ও সিল
```

