import argparse
import os
from Snp2TraitNet.utils.inference_utils import *

def main():
    parser = argparse.ArgumentParser()
    
    parser.add_argument(
        '--mode',
        default='trait2gene', # snp2trait, trait2gene, gene2trait
        type=str,
        help='Inference mode: snp2trait, trait2gene, or gene2trait'
    )

    parser.add_argument(
        '--keyword',
        required=True,
        type=str,
        help='Inference mode: snp2trait, trait2gene, or gene2trait'
    )
    
    parser.add_argument(
        '--ckpt_path',
        default='output/snp2trait/checkpoints/snp2trait-checkpoint.ckpt',
        type=str,
        help='Path to model checkpoint.'
    )
    
    parser.add_argument(
        '--data_path',
        default='datasets/snp2trait.csv',
        type=str,
        help='Path to snp2trait dataset.'
    )

    parser.add_argument(
        '--output_path',
        default='output/output.txt',
        type=str,
        help='Path to outputfile.'
    )
        
    args = parser.parse_args()
    
    s2tdm, df, lm = load_snp2trait_net(args.data_path, args.ckpt_path)
    
    if args.mode == 'trait2gene':
        codes = searh_codes_in_ontologies(args.keyword)
        filtered_codes = filter_codes_by_dataframe(codes, df)
        snps_list = retrieve_snps_from_trait_codes(filtered_codes, s2tdm, lm)
        potential_genes = get_gene_names_from_snps_list(snps_list, filtered_codes, s2tdm, df)
        output = [args.keyword] + potential_genes
    elif args.mode == 'gene2trait':
        snps_list = get_snps_by_gene_name(args.keyword, df)
        traits_list = retrieve_traits_from_snps_list(snps_list, s2tdm, lm, topk=5)
        traits_names_list = retrieve_traits_names(traits_list, s2tdm, df)
        output = [args.keyword] + traits_names_list
    elif args.mode == 'snp2trait':
        snps_list = [args.keyword]
        traits_list = retrieve_traits_from_snps_list(snps_list, s2tdm, lm, topk=5)
        traits_names_list = retrieve_traits_names(traits_list, s2tdm, df)
        output = [args.keyword] + traits_names_list
    with open(args.output_path, "w") as f:
        f.write("\n".join(output))



if __name__ == "__main__":
    main()