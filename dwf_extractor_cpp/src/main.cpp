#include "binary_analyzer.h"
#include "binary_reader.h"
#include "dwf_container.h"
#include "dwfx_container.h"
#include "file_classifier.h"
#include "xml_inventory.h"
#include "xml_relationship_parser.h"
#include "namespace_analyzer.h"
#include "drawing_analyzer.h"
#include "geometry.h"
#include "geometry_test.h"
#include "json_writer.h"
#include "logger.h"
#include "w2d_parser.h"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char** argv)
{
    // ========================================================================
    // STEP 0: Parse command-line arguments
    // ========================================================================
    
    std::string input_path;
    bool test_geometry = false;
    bool enable_debug = false;
    bool enable_log_file = true;
    bool export_opcodes = false;
    bool analyze_mode = false;
    bool extract_container = false;
    bool classify_internal = false;
    bool classify_inventory = false;
    bool build_graph = false;
    bool analyze_namespaces = false;
    bool analyze_drawings = false;

    if (argc > 1) {
        input_path = argv[1];
        for (int i = 2; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg == "--test-geometry") {
                test_geometry = true;
            } else if (arg == "--debug") {
                enable_debug = true;
            } else if (arg == "--no-log-file") {
                enable_log_file = false;
            } else if (arg == "--export-opcodes") {
                export_opcodes = true;
            } else if (arg == "--analyze") {
                analyze_mode = true;
            } else if (arg == "--extract-container") {
                extract_container = true;
            } else if (arg == "--classify-internal") {
                classify_internal = true;
            } else if (arg == "--classify-inventory") {
                classify_inventory = true;
            } else if (arg == "--build-graph") {
                build_graph = true;
            } else if (arg == "--analyze-namespaces") {
                analyze_namespaces = true;
            } else if (arg == "--analyze-drawings") {
                analyze_drawings = true;
            }
        }
    } else {
        std::cerr << "Usage: dwf_extractor <path-to-dwf-file> [options]\n";
        std::cerr << "Options:\n";
        std::cerr << "  --test-geometry         Run geometry serialization test\n";
        std::cerr << "  --debug                 Enable debug-level logging\n";
        std::cerr << "  --no-log-file           Disable file logging\n";
        std::cerr << "  --export-opcodes        Export discovered opcodes to JSON\n";
        std::cerr << "  --analyze               Run binary discovery mode (reports structure without interpretation)\n";
        std::cerr << "  --extract-container     Extract DWFx ZIP container to output/extracted/\n";
        std::cerr << "  --classify-internal     Classify extracted files (XML, W2D, Image, Font, Metadata, Unknown)\n";
        std::cerr << "  --classify-inventory    Create XML inventory with root elements and namespaces\n";
        std::cerr << "  --build-graph           Build XML relationship graph showing file references\n";
        std::cerr << "  --analyze-namespaces    Extract all XML namespaces and their usage\n";
        std::cerr << "  --analyze-drawings      Extract drawing sheets and associated resources\n";
        return 1;
    }

    // ========================================================================
    // STEP 1: Initialize logging system
    // ========================================================================
    
    dwf_extractor::LogLevel min_level = enable_debug ? dwf_extractor::LogLevel::Debug : dwf_extractor::LogLevel::Info;
    
    std::filesystem::path log_file;
    if (enable_log_file) {
        log_file = std::filesystem::current_path() / "dwf_extractor.log";
    }
    
    dwf_extractor::Logger::instance().initialize(log_file, min_level, true);

    // If geometry test flag is set, run the test
    if (test_geometry) {
        dwf_extractor::Logger::instance().info("Running geometry serialization test");
        dwf_extractor::test_geometry_serialization();
        dwf_extractor::Logger::instance().info("Geometry test completed");
        return 0;
    }

    // If analyze mode is requested, run binary discovery and exit
    if (analyze_mode) {
        dwf_extractor::Logger::instance().info("Binary Analysis Mode: Starting discovery");
        
        dwf_extractor::BinaryAnalyzer analyzer;
        if (!analyzer.analyze(input_path)) {
            std::string error_msg = "Analysis failed: " + analyzer.error_message();
            dwf_extractor::Logger::instance().error(error_msg);
            std::cerr << error_msg << "\n";
            return 1;
        }

        // Write discovery report
        const std::filesystem::path output_dir = std::filesystem::path(input_path).parent_path().parent_path() / "output";
        std::filesystem::create_directories(output_dir);
        const std::filesystem::path report_path = output_dir / "discovery_report.json";

        std::ofstream report_file(report_path, std::ios::trunc);
        if (!report_file) {
            std::string error_msg = "Failed to write discovery report";
            dwf_extractor::Logger::instance().error(error_msg);
            std::cerr << error_msg << "\n";
            return 1;
        }

        report_file << analyzer.report_json();
        report_file.close();

        std::string msg = "Binary discovery report: " + report_path.string();
        dwf_extractor::Logger::instance().info(msg);
        std::cout << msg << "\n";
        dwf_extractor::Logger::instance().close();
        return 0;
    }

    // If container extraction is requested, extract and exit
    if (extract_container) {
        dwf_extractor::Logger::instance().info("Container Extraction Mode: Starting DWFx extraction");
        
        if (!dwf_extractor::DWFxContainer::is_dwfx(input_path)) {
            std::string error_msg = "File is not a DWFx container (not ZIP format)";
            dwf_extractor::Logger::instance().error(error_msg);
            std::cerr << error_msg << "\n";
            return 1;
        }

        dwf_extractor::DWFxContainer container;
        if (!container.open(input_path)) {
            std::string error_msg = "Failed to open container: " + container.error_message();
            dwf_extractor::Logger::instance().error(error_msg);
            std::cerr << error_msg << "\n";
            return 1;
        }

        if (!container.extract_all("output/extracted")) {
            std::string error_msg = "Failed to extract container: " + container.error_message();
            dwf_extractor::Logger::instance().error(error_msg);
            std::cerr << error_msg << "\n";
            return 1;
        }

        if (!container.write_manifest("output/container_manifest.json")) {
            std::string error_msg = "Failed to write manifest: " + container.error_message();
            dwf_extractor::Logger::instance().error(error_msg);
            std::cerr << error_msg << "\n";
            return 1;
        }

        std::string msg = "Container extraction complete - " + std::to_string(container.entry_count()) + " files extracted";
        dwf_extractor::Logger::instance().info(msg);
        std::cout << msg << "\n";
        std::cout << "Extraction location: output/extracted/\n";
        std::cout << "Manifest file: output/container_manifest.json\n";

        // If classify-internal flag is set, classify the extracted files
        if (classify_internal) {
            dwf_extractor::Logger::instance().info("Internal File Classification: Starting classification of extracted files");
            std::cout << "\nClassifying extracted files...\n";

            dwf_extractor::FileClassifier classifier;
            if (!classifier.scan_directory("output/extracted")) {
                std::string error_msg = "Failed to scan extracted files: " + classifier.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            if (!classifier.write_manifest("output/internal_manifest.json")) {
                std::string error_msg = "Failed to write classification manifest: " + classifier.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            dwf_extractor::Logger::instance().info("Internal File Classification: Complete");
            std::cout << "Classification complete\n";
            std::cout << "Internal manifest: output/internal_manifest.json\n";
        }

        // If classify-inventory flag is set, create XML inventory
        if (classify_inventory) {
            dwf_extractor::Logger::instance().info("XML Inventory: Starting creation of file inventory");
            std::cout << "\nCreating XML inventory...\n";

            dwf_extractor::XmlInventory inventory;
            if (!inventory.scan_directory("output/extracted")) {
                std::string error_msg = "Failed to scan directory for inventory: " + inventory.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            if (!inventory.write_manifest("output/file_inventory.json")) {
                std::string error_msg = "Failed to write inventory manifest: " + inventory.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            dwf_extractor::Logger::instance().info("XML Inventory: Complete");
            std::cout << "Inventory complete\n";
            std::cout << "Inventory manifest: output/file_inventory.json\n";
        }

        // If build-graph flag is set, build relationship graph
        if (build_graph) {
            dwf_extractor::Logger::instance().info("Relationship Graph: Starting construction of XML relationship graph");
            std::cout << "\nBuilding relationship graph...\n";

            dwf_extractor::XmlRelationshipParser parser;
            if (!parser.parse_xml_files("output/extracted", "output/file_inventory.json")) {
                std::string error_msg = "Failed to parse XML files: " + parser.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            if (!parser.write_manifest("output/relationship_graph.json")) {
                std::string error_msg = "Failed to write relationship graph: " + parser.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            dwf_extractor::Logger::instance().info("Relationship Graph: Complete");
            std::cout << "Graph construction complete\n";
            std::cout << "Relationship graph: output/relationship_graph.json\n";
        }

        // If analyze-namespaces flag is set, analyze all XML namespaces
        if (analyze_namespaces) {
            dwf_extractor::Logger::instance().info("Namespace Analysis: Starting XML namespace extraction");
            std::cout << "\nAnalyzing XML namespaces...\n";

            dwf_extractor::NamespaceAnalyzer analyzer;
            if (!analyzer.scan_xml_files("output/extracted")) {
                std::string error_msg = "Failed to scan XML files for namespaces: " + analyzer.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            if (!analyzer.write_manifest("output/namespaces.json")) {
                std::string error_msg = "Failed to write namespace manifest: " + analyzer.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            dwf_extractor::Logger::instance().info("Namespace Analysis: Complete");
            std::cout << "Namespace analysis complete\n";
            std::cout << "Namespace manifest: output/namespaces.json\n";
        }

        // If analyze-drawings flag is set, analyze drawing sheets and resources
        if (analyze_drawings) {
            dwf_extractor::Logger::instance().info("Drawing Analysis: Starting extraction of drawing sheets and resources");
            std::cout << "\nAnalyzing drawing sheets and resources...\n";

            dwf_extractor::DrawingAnalyzer drawing_analyzer;
            if (!drawing_analyzer.analyze_drawings("output/extracted", 
                                                    "output/extracted/manifest.xml",
                                                    "output/relationship_graph.json")) {
                std::string error_msg = "Failed to analyze drawings: " + drawing_analyzer.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            if (!drawing_analyzer.write_manifest("output/drawing_manifest.json")) {
                std::string error_msg = "Failed to write drawing manifest: " + drawing_analyzer.error_message();
                dwf_extractor::Logger::instance().error(error_msg);
                std::cerr << error_msg << "\n";
                return 1;
            }

            dwf_extractor::Logger::instance().info("Drawing Analysis: Complete");
            std::cout << "Drawing analysis complete\n";
            std::cout << "Drawing manifest: output/drawing_manifest.json\n";
        }

        dwf_extractor::Logger::instance().close();
        return 0;
    }

    // ========================================================================
    // STEP 2: Open DWF file
    // ========================================================================
    
    std::filesystem::path file_path(input_path);
    if (!std::filesystem::exists(file_path) || !std::filesystem::is_regular_file(file_path)) {
        std::string error_msg = "Input file does not exist or is not a regular file: " + input_path;
        dwf_extractor::Logger::instance().error(error_msg);
        std::cerr << error_msg << "\n";
        return 1;
    }

    dwf_extractor::Logger::instance().info("DWF Extraction Pipeline Starting");
    std::cout << "Input file: " << file_path.string() << "\n";

    // ========================================================================
    // STEP 3: Load DWF container and locate sections
    // ========================================================================
    
    dwf_extractor::DwfContainer container(file_path);
    if (!container.load()) {
        std::string error_msg = "Failed to load container: " + container.error_message();
        dwf_extractor::Logger::instance().error(error_msg);
        std::cerr << error_msg << "\n";
        return 1;
    }

    dwf_extractor::Logger::instance().info("Container loaded - sections located");
    
    // ========================================================================
    // STEP 4: Locate W2D sections in container
    // ========================================================================
    
    const auto& sections = container.sections();
    std::vector<const dwf_extractor::Section*> w2d_sections;
    
    for (const auto& section : sections) {
        // W2D sections are typically embedded in the archive or identified by content
        dwf_extractor::Logger::instance().debug("Scanning section: " + section.name());
        if (section.name().find("W2D") != std::string::npos || 
            section.name().find("Drawing") != std::string::npos) {
            w2d_sections.push_back(&section);
        }
    }
    
    if (w2d_sections.empty()) {
        dwf_extractor::Logger::instance().info("No explicit W2D sections found - parser will search container");
    } else {
        std::string msg = "Found " + std::to_string(w2d_sections.size()) + " W2D section(s)";
        dwf_extractor::Logger::instance().info(msg);
    }

    // ========================================================================
    // STEP 5: Pass stream/data to W2D parser and build geometry objects
    // ========================================================================
    
    dwf_extractor::Logger::instance().info("Parsing W2D sections and building geometry");
    
    dwf_extractor::W2dParser parser(container);
    if (!parser.parse()) {
        std::string error_msg = "Parse step failed: " + parser.error_message();
        dwf_extractor::Logger::instance().error(error_msg);
        std::cerr << error_msg << "\n";
        return 1;
    }

    // Collect all parsed geometry objects
    std::vector<dwf_extractor::Line> all_lines = parser.lines();
    std::vector<dwf_extractor::Polyline> all_polylines = parser.polylines();
    std::vector<dwf_extractor::Polygon> all_polygons = parser.polygons();
    std::vector<dwf_extractor::Circle> all_circles = parser.circles();
    std::vector<dwf_extractor::Text> all_texts = parser.texts();
    std::vector<dwf_extractor::Layer> all_layers = parser.layers();
    std::vector<dwf_extractor::Dimension> all_dimensions = parser.dimensions();

    std::string geometry_summary = 
        "Parsed geometry: " + std::to_string(all_lines.size()) + " lines, " +
        std::to_string(all_polylines.size()) + " polylines, " +
        std::to_string(all_polygons.size()) + " polygons, " +
        std::to_string(all_circles.size()) + " circles, " +
        std::to_string(all_texts.size()) + " texts, " +
        std::to_string(all_layers.size()) + " layers, " +
        std::to_string(all_dimensions.size()) + " dimensions";
    dwf_extractor::Logger::instance().debug(geometry_summary);

    // ========================================================================
    // STEP 5b: Export opcode discovery data if requested
    // ========================================================================
    
    if (export_opcodes) {
        const std::filesystem::path output_dir = file_path.parent_path().parent_path() / "output";
        std::filesystem::create_directories(output_dir);
        const std::filesystem::path opcode_report = output_dir / "opcode_discovery.json";
        
        std::ofstream opcode_file(opcode_report, std::ios::trunc);
        if (opcode_file) {
            opcode_file << parser.export_opcode_discovery();
            opcode_file.close();
            
            std::string opcode_msg = "Opcode discovery report: " + opcode_report.string();
            dwf_extractor::Logger::instance().info(opcode_msg);
            std::cout << opcode_msg << "\n";
        }
    }

    // ========================================================================
    // STEP 6: Serialize geometry to JSON format
    // ========================================================================
    
    dwf_extractor::Logger::instance().info("Serializing geometry to JSON");
    
    const auto& document = container.document();
    dwf_extractor::JsonWriter writer(document, container.sections());
    const std::string json = writer.write_with_geometry(
        all_layers,
        all_lines,
        all_polylines,
        all_polygons,
        all_circles,
        all_texts,
        all_dimensions
    );

    // ========================================================================
    // STEP 7: Write JSON output to file
    // ========================================================================
    
    const std::filesystem::path output_dir = file_path.parent_path().parent_path() / "output";
    std::filesystem::create_directories(output_dir);
    const std::filesystem::path output_path = output_dir / "extracted.json";

    std::ofstream output(output_path, std::ios::trunc);
    if (!output) {
        std::string error_msg = "Failed to write output JSON";
        dwf_extractor::Logger::instance().error(error_msg);
        std::cerr << error_msg << "\n";
        return 1;
    }

    output << json;
    output.close();

    // ========================================================================
    // STEP 8: Completion summary
    // ========================================================================
    
    std::string success_msg = "JSON extraction complete: " + output_path.string();
    dwf_extractor::Logger::instance().info(success_msg);
    std::cout << success_msg << "\n";
    
    if (enable_log_file && !log_file.empty()) {
        std::cout << "Log file: " << log_file.string() << "\n";
    }
    
    dwf_extractor::Logger::instance().close();
    return 0;
}
