using UnityEditor ;

using UnityEngine ;


namespace DungeonModelMaster
{
	/// <summary>取り込みの設定。プロジェクトにファイルを増やさないよう、この PC の EditorPrefs に保存する。</summary>
	public static class ImportSettings
	{
		public const string DefaultRoot		= "Assets/DungeonModelMaster" ;
		public const string SurfaceShader	= "DungeonModelMaster/Dungeon Surface" ;
		public const string StandardShader	= "Universal Render Pipeline/Lit" ;

		private static string Key => $"DungeonModelMaster.{Application.dataPath}" ;

		/// <summary>読み書きするフォルダ。この外には何も作らない。</summary>
		public static string Root
		{
			get => EditorPrefs.GetString( $"{Key}.Root", DefaultRoot ) ;
			set => EditorPrefs.SetString( $"{Key}.Root", value ) ;
		}

		/// <summary>新しく作るマテリアルに、専用シェーダーを使うか。</summary>
		public static bool UsesSurfaceShader
		{
			get => EditorPrefs.GetBool( $"{Key}.UsesSurfaceShader", true ) ;
			set => EditorPrefs.SetBool( $"{Key}.UsesSurfaceShader", value ) ;
		}

		public static bool IsValidRoot( string root )
		{
			return root != null && root.StartsWith( "Assets/" ) && root.Contains( ".." ) == false && AssetDatabase.IsValidFolder( root ) ;
		}
	}

	public sealed class ImportSettingsWindow : EditorWindow
	{
		private string m_root ;

		[MenuItem( "Tools/DungeonModelMaster/Settings", priority = 20 )]
		private static void Open()
		{
			GetWindow<ImportSettingsWindow>( true, "DungeonModelMaster" ).minSize = new Vector2( 440, 190 ) ;
		}

		private void OnEnable()
		{
			m_root = ImportSettings.Root ;
		}

		private void OnGUI()
		{
			EditorGUILayout.Space() ;
			m_root = EditorGUILayout.TextField( "取り込むフォルダ", m_root ) ;
			bool isValid = ImportSettings.IsValidRoot( m_root ) ;

			if( isValid == false )
			{
				EditorGUILayout.HelpBox( "Assets の中にあるフォルダを指定してください。", MessageType.Warning ) ;
			}
			else
			{
				ImportSettings.Root = m_root ;
			}

			int selected = EditorGUILayout.Popup( "シェーダー", ImportSettings.UsesSurfaceShader ? 0 : 1, new[]{ "専用（モデルの陰影を使う）", "URP 標準（Lit）" } ) ;
			ImportSettings.UsesSurfaceShader = selected == 0 ;

			EditorGUILayout.HelpBox( "シェーダーの選択は、新しく作るマテリアルに使います。作成済みのものは、下のボタンで切り替えます。", MessageType.Info ) ;

			using( new EditorGUI.DisabledScope( isValid == false ) )
			{
				if( GUILayout.Button( "作成済みのマテリアルのシェーダーを切り替える" ) )
				{
					PartImporter.SwitchShaders() ;
				}

				if( GUILayout.Button( "取り込む" ) )
				{
					PartImporter.ImportFromMenu() ;
				}
			}
		}
	}
}
